from __future__ import annotations

import json
import logging
import uuid
import urllib.error
import urllib.request

from app.config import settings

log = logging.getLogger("apogee-worker")
API = "https://discord.com/api/v10"
LIMIT = 1900


def _chunks(text: str) -> list[str]:
    text = (text or "").strip() or "(empty reply)"
    if len(text) <= LIMIT:
        return [text]
    parts: list[str] = []
    rest = text
    while rest:
        parts.append(rest[:LIMIT])
        rest = rest[LIMIT:]
    return parts[:5]


def _post_json(url: str, headers: dict, body: dict) -> None:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()


def _post_image(url: str, token: str, payload: dict, image: bytes) -> None:
    boundary = "----Apogee" + uuid.uuid4().hex
    payload_json = json.dumps(payload)
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="payload_json"\r\n'
        f"Content-Type: application/json\r\n\r\n"
        f"{payload_json}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files[0]"; filename="screenshot.jpg"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")
    data = head + image + tail
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bot {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "ApogeeBot (https://github.com/apogee, 0.1)",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def reply(
    channel_id: str | None,
    content: str,
    message_id: str | None = None,
    image: bytes | None = None,
) -> None:
    token = settings.discord_bot_token
    if not channel_id or not token or token == "unset":
        return
    url = f"{API}/channels/{channel_id}/messages"
    chunks = _chunks(content)
    try:
        for i, chunk in enumerate(chunks):
            body: dict = {"content": chunk, "allowed_mentions": {"parse": []}}
            if i == 0 and message_id:
                body["message_reference"] = {
                    "message_id": message_id,
                    "fail_if_not_exists": False,
                }
            if i == 0 and image:
                _post_image(url, token, body, image)
            else:
                _post_json(
                    url,
                    {
                        "Authorization": f"Bot {token}",
                        "Content-Type": "application/json",
                        "User-Agent": "ApogeeBot (https://github.com/apogee, 0.1)",
                    },
                    body,
                )
    except urllib.error.HTTPError as exc:
        log.warning("discord reply failed channel=%s status=%s body=%s", channel_id, exc.code, exc.read()[:300])
    except OSError as exc:
        log.warning("discord reply failed channel=%s err=%s", channel_id, exc)
