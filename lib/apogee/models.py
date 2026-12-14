from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid4().hex


class Caps(BaseModel):
    messages_per_day: int = 30
    tool_calls_per_day: int = 40
    search_queries_per_day: int = 20
    max_tool_rounds: int = 8
    max_tokens_per_job: int = 50_000


class Usage(BaseModel):
    date: str
    messages: int = 0
    tool_calls: int = 0
    search_queries: int = 0


class UserDoc(BaseModel):
    user_id: str
    plan: str = "free"
    caps: Caps = Field(default_factory=Caps)
    usage: Usage
    created_at: datetime
    updated_at: datetime


class AdminPlanRequest(BaseModel):
    user_id: str = Field(min_length=1)
    plan: str = "free"
    caps: dict[str, int] | None = None


class EnqueueJobRequest(BaseModel):
    user_id: str = Field(min_length=1)
    message: str = Field(min_length=1, max_length=16_000)
    escalate: bool = False


class JobMessage(BaseModel):
    job_id: str
    user_id: str
    message: str
    escalate: bool = False
    created_at: str
    discord_channel_id: str | None = None
    discord_message_id: str | None = None

    @classmethod
    def create(
        cls,
        user_id: str,
        message: str,
        escalate: bool = False,
        discord_channel_id: str | None = None,
        discord_message_id: str | None = None,
    ) -> JobMessage:
        return cls(
            job_id=new_id(),
            user_id=user_id,
            message=message,
            escalate=escalate,
            created_at=utcnow().isoformat(),
            discord_channel_id=discord_channel_id,
            discord_message_id=discord_message_id,
        )


class CapExceeded(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def today_utc() -> str:
    return utcnow().date().isoformat()


def usage_for_today(raw: dict[str, Any] | None) -> Usage:
    today = today_utc()
    if not raw or raw.get("date") != today:
        return Usage(date=today)
    return Usage.model_validate(raw)
