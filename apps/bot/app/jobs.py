from __future__ import annotations

import json
import logging

from google.cloud import pubsub_v1
from google.cloud.pubsub_v1.types import PublisherOptions

from apogee.models import JobMessage
from app.config import settings

log = logging.getLogger("apogee-bot")

_publisher = pubsub_v1.PublisherClient(
    publisher_options=PublisherOptions(enable_message_ordering=True)
)
_topic_path = _publisher.topic_path(settings.gcp_project, settings.pubsub_topic)


def publish(job: JobMessage) -> str:
    future = _publisher.publish(
        _topic_path,
        json.dumps(job.model_dump()).encode("utf-8"),
        ordering_key=job.user_id,
        job_id=job.job_id,
        user_id=job.user_id,
    )
    message_id = future.result(timeout=30)
    log.info("published job=%s user=%s pubsub=%s", job.job_id, job.user_id, message_id)
    return message_id
