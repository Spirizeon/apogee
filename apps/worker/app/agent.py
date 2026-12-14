from __future__ import annotations

import logging
import time
from typing import Any, Callable

from google import genai
from google.genai import types

from apogee.db import add_tool_call, increment_usage
from apogee.models import Caps, usage_for_today
from app.browser import act as browser_act
from app.browser import close as browser_close
from app.browser import last_jpeg as browser_jpeg
from app.config import settings
from app.sandbox import read_page, run_code

log = logging.getLogger("apogee-worker")

SYSTEM = """You are Apogee. You have a real headless Chromium and a code sandbox. Use them. Get the task done.

browser — real Chromium. Actions: navigate, snapshot, screenshot, click, click_xy, type, press, wait.
Every action returns a JPEG screenshot of the viewport (1280x720) plus DOM refs.
You CAN see the page. Never say you only have text mode or cannot screenshot.
click_xy: x,y in 0-1000 over the screenshot (0,0 top-left, 1000,1000 bottom-right).
click/type: numbered refs from the DOM list.

read_page — one-shot public URL fetch, no clicking.
run_code — Python 3 in gVisor, no network.
Need live facts? browser navigate to a search or the site. Do not refuse the web.

Do not say you cannot access the web or log in. You can. If a tool fails, retry or try another path, then report what happened.
Keep answers short.
"""

RUN_CODE = types.FunctionDeclaration(
    name="run_code",
    description="Run Python 3 in an isolated gVisor sandbox with no network. Return stdout/stderr.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "code": types.Schema(type=types.Type.STRING, description="Python source to execute"),
        },
        required=["code"],
    ),
)

READ_PAGE = types.FunctionDeclaration(
    name="read_page",
    description="Fetch a public http(s) URL inside a sandbox and return visible text.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "url": types.Schema(type=types.Type.STRING, description="Absolute http or https URL"),
        },
        required=["url"],
    ),
)

BROWSER = types.FunctionDeclaration(
    name="browser",
    description=(
        "Control Chromium with screenshots. navigate needs url. "
        "click/type need ref. click_xy needs x,y in 0-1000 on the screenshot. "
        "type needs text. press needs key. wait needs seconds."
    ),
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "action": types.Schema(
                type=types.Type.STRING,
                description="navigate | snapshot | screenshot | click | click_xy | type | press | wait",
            ),
            "url": types.Schema(type=types.Type.STRING, description="For navigate"),
            "ref": types.Schema(type=types.Type.INTEGER, description="Element index from snapshot"),
            "text": types.Schema(type=types.Type.STRING, description="For type"),
            "key": types.Schema(type=types.Type.STRING, description="For press, e.g. Enter"),
            "seconds": types.Schema(type=types.Type.INTEGER, description="For wait, 1-15"),
            "x": types.Schema(type=types.Type.NUMBER, description="click_xy 0-1000 left to right"),
            "y": types.Schema(type=types.Type.NUMBER, description="click_xy 0-1000 top to bottom"),
        },
        required=["action"],
    ),
)

TOOLS = [
    types.Tool(function_declarations=[BROWSER, RUN_CODE, READ_PAGE]),
]


_CLIENT: genai.Client | None = None


def _client() -> genai.Client:
    global _CLIENT
    if _CLIENT is None:
        if settings.gemini_api_key:
            _CLIENT = genai.Client(api_key=settings.gemini_api_key)
        else:
            _CLIENT = genai.Client(
                vertexai=True,
                project=settings.gcp_project,
                location=settings.vertex_location,
            )
        log.info("gemini client ready tools=browser,run_code,read_page (no built-in search)")
    return _CLIENT


def _friendly_error(exc: BaseException) -> str:
    msg = str(exc)
    low = msg.lower()
    if "402" in msg or "prepayment" in low or "prepay" in low:
        return (
            "Gemini prepaid credits are empty for this project. "
            "Add credits in AI Studio (https://aistudio.google.com/projects) then try again."
        )
    if "403" in msg or "supported region" in low:
        return (
            "Gemini on Vertex is blocked for this billing account/region. "
            "India/APAC accounts need AI Studio prepaid credits on the same GCP project."
        )
    return f"I couldn't complete that request ({msg[:300]})."


def _text_of(response: types.GenerateContentResponse) -> str:
    try:
        text = response.text
        if text:
            return text.strip()
    except Exception:
        pass
    cand = (response.candidates or [None])[0]
    if not cand or not cand.content:
        return ""
    parts = []
    for part in cand.content.parts or []:
        if getattr(part, "text", None):
            parts.append(part.text)
    return "\n".join(parts).strip()


def _function_calls(response: types.GenerateContentResponse) -> list[types.FunctionCall]:
    cand = (response.candidates or [None])[0]
    if not cand or not cand.content:
        return []
    calls = []
    for part in cand.content.parts or []:
        fc = getattr(part, "function_call", None)
        if fc and getattr(fc, "name", None):
            calls.append(fc)
    return calls


def _grounded(response: types.GenerateContentResponse) -> bool:
    cand = (response.candidates or [None])[0]
    if not cand:
        return False
    meta = getattr(cand, "grounding_metadata", None)
    if not meta:
        return False
    queries = getattr(meta, "web_search_queries", None) or getattr(meta, "grounding_chunks", None)
    return bool(queries)


def _execute_tool(name: str, args: dict[str, Any], job_id: str) -> tuple[bool, str]:
    if name == "run_code":
        return run_code(str(args.get("code", "")))
    if name == "read_page":
        return read_page(str(args.get("url", "")))
    if name == "browser":
        return browser_act(job_id, args)
    return False, f"unknown tool {name}"


def _log_args(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "browser" and args.get("action") == "type":
        redacted = dict(args)
        redacted["text"] = "[redacted]"
        return redacted
    return args


def run_job(
    *,
    db,
    user_id: str,
    job_id: str,
    user_text: str,
    history: list[dict[str, Any]],
    user: dict[str, Any],
    escalate: bool,
    on_status: Callable[[str], None] | None = None,
) -> tuple[str, str, bytes | None]:
    """Returns (reply_text, model_used, last screenshot jpeg)."""
    caps = Caps.model_validate(user.get("caps") or {})
    usage = usage_for_today(user.get("usage"))
    tools_left = max(0, caps.tool_calls_per_day - usage.tool_calls)
    search_left = max(0, caps.search_queries_per_day - usage.search_queries)
    max_rounds = max(1, min(caps.max_tool_rounds, 24))

    contents: list[types.Content] = []
    for row in history[-10:]:
        role = "user" if row.get("role") == "user" else "model"
        content = (row.get("content") or "").strip()
        if content:
            contents.append(types.Content(role=role, parts=[types.Part(text=content)]))
    contents.append(types.Content(role="user", parts=[types.Part(text=user_text)]))

    model = settings.vertex_escalate_model if escalate else settings.vertex_model
    client = _client()
    afc = None
    try:
        afc = types.AutomaticFunctionCallingConfig(disable=True)
    except Exception:
        afc = None
    config_kwargs: dict[str, Any] = {
        "system_instruction": SYSTEM,
        "tools": TOOLS,
        "temperature": 0.3,
        "max_output_tokens": 4096,
    }
    if afc is not None:
        config_kwargs["automatic_function_calling"] = afc
    config = types.GenerateContentConfig(**config_kwargs)

    last_error: str | None = None
    try:
        for attempt, active_model in enumerate((model, settings.vertex_escalate_model)):
            if attempt == 1 and active_model == model:
                break
            try:
                reply = _loop(
                    client=client,
                    db=db,
                    user_id=user_id,
                    job_id=job_id,
                    model=active_model,
                    contents=list(contents),
                    config=config,
                    max_rounds=max_rounds,
                    tools_left=tools_left,
                    search_left=search_left,
                    on_status=on_status,
                )
                if reply:
                    return reply, active_model, browser_jpeg(job_id)
                last_error = "empty model response"
            except Exception as exc:
                last_error = str(exc)
                log.exception("vertex attempt failed model=%s", active_model)
                if on_status:
                    on_status(f"escalate after error: {exc}")
        return (
            _friendly_error(Exception(last_error or "unknown error")),
            settings.vertex_escalate_model,
            browser_jpeg(job_id),
        )
    finally:
        browser_close(job_id)


def _send(chat, payload):
    if isinstance(payload, types.Content):
        return chat.send_message(payload.parts or [])
    return chat.send_message(payload)


def _loop(
    *,
    client: genai.Client,
    db,
    user_id: str,
    job_id: str,
    model: str,
    contents: list[types.Content],
    config: types.GenerateContentConfig,
    max_rounds: int,
    tools_left: int,
    search_left: int,
    on_status: Callable[[str], None] | None,
) -> str:
    # Chat keeps Gemini 3 thought_signature on functionCall parts.
    history = contents[:-1] if contents else []
    first = contents[-1] if contents else types.Content(role="user", parts=[types.Part(text="hello")])
    chat = client.chats.create(model=model, config=config, history=history)
    payload: Any = first
    response = None
    for round_i in range(max_rounds):
        if on_status:
            on_status(f"model {model} round {round_i + 1}")
        try:
            response = _send(chat, payload)
        except Exception as exc:
            msg = str(exc).lower()
            if "thought_signature" in msg or "server_side_tool" in msg:
                raise
            raise
        if _grounded(response):
            increment_usage(db, user_id, search_queries=1)
            search_left = max(0, search_left - 1)

        calls = _function_calls(response)
        if not calls:
            return _text_of(response)

        response_parts: list[types.Part] = []
        for fc in calls:
            name = fc.name
            args = dict(fc.args or {})
            if tools_left <= 0:
                ok, result = False, "daily tool-call cap reached"
            else:
                started = time.monotonic()
                ok, result = _execute_tool(name, args, job_id)
                duration_ms = int((time.monotonic() - started) * 1000)
                add_tool_call(
                    db,
                    user_id,
                    job_id=job_id,
                    name=name,
                    args=_log_args(name, args),
                    result=result,
                    duration_ms=duration_ms,
                    ok=ok,
                )
                increment_usage(db, user_id, tool_calls=1)
                tools_left -= 1
            response_parts.append(
                types.Part.from_function_response(
                    name=name,
                    response={"ok": ok, "result": result},
                )
            )
            if name == "browser":
                jpeg = browser_jpeg(job_id)
                if jpeg:
                    try:
                        response_parts.append(
                            types.Part.from_bytes(data=jpeg, mime_type="image/jpeg")
                        )
                    except Exception:
                        response_parts.append(
                            types.Part(inline_data=types.Blob(data=jpeg, mime_type="image/jpeg"))
                        )
        payload = response_parts

    return _text_of(response) or "Stopped after the tool-round cap."
