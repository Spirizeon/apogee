from __future__ import annotations

from typing import Any

from google.cloud import firestore

from apogee.models import CapExceeded, Caps, Usage, utcnow, usage_for_today
from apogee.plans import DEFAULT_PLAN, caps_for_plan

USERS = "users"
JOBS = "jobs"
MESSAGES = "messages"
TOOL_CALLS = "tool_calls"


def client() -> firestore.Client:
    return firestore.Client()


def user_ref(db: firestore.Client, user_id: str):
    return db.collection(USERS).document(user_id)


def get_user(db: firestore.Client, user_id: str) -> dict[str, Any] | None:
    snap = user_ref(db, user_id).get()
    return snap.to_dict() if snap.exists else None


def upsert_plan(
    db: firestore.Client,
    user_id: str,
    plan: str,
    cap_overrides: dict[str, int] | None = None,
) -> dict[str, Any]:
    caps = caps_for_plan(plan, cap_overrides)
    now = utcnow()
    ref = user_ref(db, user_id)
    snap = ref.get()
    if snap.exists:
        data = snap.to_dict() or {}
        data.update(
            {
                "plan": plan,
                "caps": caps,
                "updated_at": now,
            }
        )
        if "usage" not in data:
            data["usage"] = usage_for_today(None).model_dump()
        ref.set(data, merge=True)
        return data

    data = {
        "user_id": user_id,
        "plan": plan,
        "caps": caps,
        "usage": usage_for_today(None).model_dump(),
        "created_at": now,
        "updated_at": now,
    }
    ref.set(data)
    return data


def ensure_user(db: firestore.Client, user_id: str) -> dict[str, Any]:
    existing = get_user(db, user_id)
    if existing:
        return existing
    return upsert_plan(db, user_id, DEFAULT_PLAN)


def check_and_count_message(db: firestore.Client, user_id: str) -> dict[str, Any]:
    """Atomically reset daily usage if needed, then consume one message slot."""

    ref = user_ref(db, user_id)

    @firestore.transactional
    def _txn(transaction: firestore.Transaction) -> dict[str, Any]:
        snap = ref.get(transaction=transaction)
        if not snap.exists:
            raise CapExceeded("unknown user")
        data = snap.to_dict() or {}
        caps = Caps.model_validate(data.get("caps") or caps_for_plan(data.get("plan", DEFAULT_PLAN)))
        usage = usage_for_today(data.get("usage"))
        if usage.messages >= caps.messages_per_day:
            raise CapExceeded("daily message cap reached")
        usage.messages += 1
        payload = {
            "usage": usage.model_dump(),
            "updated_at": utcnow(),
        }
        transaction.update(ref, payload)
        data.update(payload)
        return data

    return _txn(db.transaction())


def increment_usage(
    db: firestore.Client,
    user_id: str,
    *,
    tool_calls: int = 0,
    search_queries: int = 0,
) -> Usage:
    ref = user_ref(db, user_id)

    @firestore.transactional
    def _txn(transaction: firestore.Transaction) -> Usage:
        snap = ref.get(transaction=transaction)
        data = snap.to_dict() if snap.exists else {}
        usage = usage_for_today((data or {}).get("usage"))
        usage.tool_calls += tool_calls
        usage.search_queries += search_queries
        transaction.set(
            ref,
            {"usage": usage.model_dump(), "updated_at": utcnow()},
            merge=True,
        )
        return usage

    return _txn(db.transaction())


def remaining_tool_budget(user: dict[str, Any]) -> tuple[int, int]:
    caps = Caps.model_validate(user.get("caps") or caps_for_plan(user.get("plan", DEFAULT_PLAN)))
    usage = usage_for_today(user.get("usage"))
    return (
        max(0, caps.tool_calls_per_day - usage.tool_calls),
        max(0, caps.search_queries_per_day - usage.search_queries),
    )


def add_message(
    db: firestore.Client,
    user_id: str,
    *,
    job_id: str,
    role: str,
    content: str,
    model: str | None = None,
) -> str:
    ref = user_ref(db, user_id).collection(MESSAGES).document()
    ref.set(
        {
            "job_id": job_id,
            "role": role,
            "content": content,
            "model": model,
            "created_at": utcnow(),
        }
    )
    return ref.id


def add_tool_call(
    db: firestore.Client,
    user_id: str,
    *,
    job_id: str,
    name: str,
    args: dict[str, Any],
    result: str,
    duration_ms: int,
    ok: bool,
) -> str:
    ref = user_ref(db, user_id).collection(TOOL_CALLS).document()
    preview = result if len(result) <= 2000 else result[:2000] + "…"
    ref.set(
        {
            "job_id": job_id,
            "name": name,
            "args": args,
            "result_preview": preview,
            "duration_ms": duration_ms,
            "ok": ok,
            "created_at": utcnow(),
        }
    )
    return ref.id


def write_job(
    db: firestore.Client,
    user_id: str,
    job_id: str,
    **fields: Any,
) -> None:
    user_ref(db, user_id).collection(JOBS).document(job_id).set(
        {"updated_at": utcnow(), **fields},
        merge=True,
    )


def recent_messages(db: firestore.Client, user_id: str, limit: int = 12) -> list[dict[str, Any]]:
    docs = (
        user_ref(db, user_id)
        .collection(MESSAGES)
        .order_by("created_at", direction=firestore.Query.DESCENDING)
        .limit(limit)
        .stream()
    )
    rows = [d.to_dict() or {} for d in docs]
    rows.reverse()
    return rows
