from __future__ import annotations

import asyncio
import base64
import json
import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from apogee.db import (
    add_message,
    check_and_count_message,
    client as firestore_client,
    ensure_user,
    recent_messages,
    write_job,
)
from apogee.models import CapExceeded, JobMessage
from app.agent import run_job
from app.discord_reply import reply as discord_reply
from app.sandbox import sandbox_available

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("apogee-worker")

app = FastAPI(title="apogee-worker", version="0.1.0")
_db = firestore_client()


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": "apogee-worker",
        "sandbox": sandbox_available(),
    }


@app.post("/pubsub")
async def pubsub_push(request: Request):
    try:
        envelope = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="invalid json") from exc

    message = envelope.get("message") or {}
    data_b64 = message.get("data")
    if not data_b64:
        # Ack empty/control pushes so they don't retry forever.
        return JSONResponse({"status": "ignored"}, status_code=200)

    try:
        payload = json.loads(base64.b64decode(data_b64).decode("utf-8"))
        job = JobMessage.model_validate(payload)
    except Exception as exc:
        log.warning("bad job payload: %s", exc)
        return JSONResponse({"status": "bad-payload"}, status_code=200)

    log.info("job start id=%s user=%s", job.job_id, job.user_id)
    write_job(_db, job.user_id, job.job_id, status="running", message=job.message)

    try:
        ensure_user(_db, job.user_id)
        user = check_and_count_message(_db, job.user_id)
    except CapExceeded as exc:
        write_job(_db, job.user_id, job.job_id, status="capped", error=exc.reason)
        text = f"Cap reached: {exc.reason}"
        add_message(
            _db,
            job.user_id,
            job_id=job.job_id,
            role="assistant",
            content=text,
        )
        discord_reply(job.discord_channel_id, text, job.discord_message_id)
        return JSONResponse({"status": "capped", "reason": exc.reason}, status_code=200)

    add_message(_db, job.user_id, job_id=job.job_id, role="user", content=job.message)
    history = recent_messages(_db, job.user_id, limit=12)

    def on_status(note: str) -> None:
        log.info("job=%s %s", job.job_id, note)
        write_job(_db, job.user_id, job.job_id, status="running", note=note)

    try:
        reply, model, shot = await asyncio.to_thread(
            run_job,
            db=_db,
            user_id=job.user_id,
            job_id=job.job_id,
            user_text=job.message,
            history=history[:-1],
            user=user,
            escalate=job.escalate,
            on_status=on_status,
        )
    except Exception as exc:
        log.exception("job failed id=%s", job.job_id)
        reply = "Something went wrong while running this job."
        model = "error"
        write_job(_db, job.user_id, job.job_id, status="error", error=str(exc)[:500])
        add_message(
            _db,
            job.user_id,
            job_id=job.job_id,
            role="assistant",
            content=reply,
            model=model,
        )
        discord_reply(job.discord_channel_id, reply, job.discord_message_id)
        return JSONResponse({"status": "error", "job_id": job.job_id}, status_code=200)

    add_message(
        _db,
        job.user_id,
        job_id=job.job_id,
        role="assistant",
        content=reply,
        model=model,
    )
    write_job(_db, job.user_id, job.job_id, status="done", model=model, reply=reply[:2000])
    discord_reply(job.discord_channel_id, reply, job.discord_message_id, image=shot)
    log.info("job done id=%s model=%s", job.job_id, model)
    return {"status": "done", "job_id": job.job_id, "model": model}
