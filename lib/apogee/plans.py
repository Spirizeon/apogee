from __future__ import annotations

from typing import Any

PLAN_CAPS: dict[str, dict[str, int]] = {
    "free": {
        "messages_per_day": 30,
        "tool_calls_per_day": 40,
        "search_queries_per_day": 20,
        "max_tool_rounds": 20,
        "max_tokens_per_job": 50_000,
    },
    "pro": {
        "messages_per_day": 200,
        "tool_calls_per_day": 300,
        "search_queries_per_day": 80,
        "max_tool_rounds": 24,
        "max_tokens_per_job": 120_000,
    },
}

DEFAULT_PLAN = "free"


def caps_for_plan(plan: str, overrides: dict[str, Any] | None = None) -> dict[str, int]:
    name = (plan or DEFAULT_PLAN).lower()
    if name not in PLAN_CAPS:
        raise ValueError(f"unknown plan {plan!r}; expected one of {sorted(PLAN_CAPS)}")
    caps = dict(PLAN_CAPS[name])
    if overrides:
        for key, value in overrides.items():
            if key not in caps:
                raise ValueError(f"unknown cap {key!r}")
            caps[key] = int(value)
    return caps
