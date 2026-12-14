from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException

from apogee.db import client as firestore_client
from apogee.db import upsert_plan
from apogee.models import AdminPlanRequest, EnqueueJobRequest, JobMessage
from app.config import settings
from app.discord_bot import bot
from app.jobs import publish

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("apogee-bot")

_db = firestore_client()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = None
    token = settings.discord_bot_token
    if token and token != "unset":
        task = asyncio.create_task(bot.start(token), name="discord-gateway")
        log.info("starting discord gateway")
    else:
        log.warning("DISCORD_BOT_TOKEN unset; HTTP only")
    try:
        yield
    finally:
        if not bot.is_closed():
            await bot.close()
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass


app = FastAPI(title="apogee-bot", version="0.1.0", lifespan=lifespan)


def require_admin(authorization: Annotated[str | None, Header()] = None) -> None:
    import secrets as pysecrets

    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    if not pysecrets.compare_digest(token, settings.admin_bearer):
        raise HTTPException(status_code=403, detail="invalid bearer token")


@app.get("/health")
@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "apogee-bot",
        "discord": "ready" if bot.is_ready() else "starting",
    }


@app.post("/admin/plan")
def set_plan(_: Annotated[None, Depends(require_admin)], body: AdminPlanRequest) -> dict:
    try:
        data = upsert_plan(_db, body.user_id, body.plan, body.caps)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log.info("plan set user=%s plan=%s", body.user_id, body.plan)
    return {"user_id": body.user_id, "plan": data["plan"], "caps": data["caps"]}


@app.post("/v1/jobs")
def enqueue_job(_: Annotated[None, Depends(require_admin)], body: EnqueueJobRequest) -> dict:
    job = JobMessage.create(body.user_id, body.message, body.escalate)
    message_id = publish(job)
    return {"job_id": job.job_id, "message_id": message_id, "status": "queued"}
