from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, Playwright, sync_playwright

log = logging.getLogger("apogee-worker")

_CHROME_ARGS = [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-extensions",
    "--hide-scrollbars",
]
_lock = threading.Lock()
_sessions: dict[str, "BrowserSession"] = {}

_SNAP_JS = """() => {
  const sel = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="textbox"]';
  const visible = (el) => {
    const s = window.getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2;
  };
  const nodes = [...document.querySelectorAll(sel)].filter(visible);
  const elements = nodes.slice(0, 80).map((el, ref) => ({
    ref,
    tag: el.tagName.toLowerCase(),
    type: el.getAttribute('type') || '',
    text: (el.innerText || el.value || el.placeholder || el.getAttribute('aria-label') || '').trim().slice(0, 120),
    name: el.getAttribute('name') || '',
    id: el.id || '',
    href: el.href || '',
  }));
  return {
    title: document.title,
    url: location.href,
    body: (document.body && document.body.innerText || '').slice(0, 5000),
    elements,
  };
}"""

_CLICK_JS = """(idx) => {
  const sel = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="textbox"]';
  const visible = (el) => {
    const s = window.getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2;
  };
  const nodes = [...document.querySelectorAll(sel)].filter(visible);
  const el = nodes[idx];
  if (!el) return false;
  el.focus();
  el.click();
  return true;
}"""

_TYPE_JS = """({idx, text}) => {
  const sel = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="textbox"]';
  const visible = (el) => {
    const s = window.getComputedStyle(el);
    if (s.display === 'none' || s.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2;
  };
  const nodes = [...document.querySelectorAll(sel)].filter(visible);
  const el = nodes[idx];
  if (!el) return false;
  el.focus();
  if ('value' in el) {
    el.value = text;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  } else {
    el.innerText = text;
  }
  return true;
}"""


@dataclass
class BrowserSession:
    pw: Playwright
    browser: Browser
    page: Page
    refs: list[dict[str, Any]] = field(default_factory=list)
    last_jpeg: bytes | None = None


def _chrome_path() -> str | None:
    for p in ("/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if Path(p).exists():
            return p
    return None


def _session(job_id: str) -> BrowserSession:
    with _lock:
        existing = _sessions.get(job_id)
        if existing:
            return existing
        pw = sync_playwright().start()
        launch: dict[str, Any] = {"headless": True, "args": _CHROME_ARGS}
        chrome = _chrome_path()
        if chrome:
            launch["executable_path"] = chrome
        browser = pw.chromium.launch(**launch)
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.set_default_timeout(25_000)
        sess = BrowserSession(pw=pw, browser=browser, page=page)
        _sessions[job_id] = sess
        log.info("browser started job=%s", job_id)
        return sess


def close(job_id: str) -> None:
    with _lock:
        sess = _sessions.pop(job_id, None)
    if not sess:
        return
    try:
        sess.browser.close()
    except Exception:
        pass
    try:
        sess.pw.stop()
    except Exception:
        pass
    log.info("browser closed job=%s", job_id)


def _snapshot(sess: BrowserSession) -> dict[str, Any]:
    data = sess.page.evaluate(_SNAP_JS)
    sess.refs = list(data.get("elements") or [])
    return data


def _grab(sess: BrowserSession) -> None:
    try:
        sess.last_jpeg = sess.page.screenshot(type="jpeg", quality=50, full_page=False)
    except Exception:
        log.exception("screenshot failed")


def _dump(sess: BrowserSession) -> str:
    _grab(sess)
    data = _snapshot(sess)
    data["screenshot"] = "attached jpeg (viewport 1280x720). click_xy uses x,y in 0-1000."
    return json.dumps(data, ensure_ascii=False)[:8000]


def last_jpeg(job_id: str) -> bytes | None:
    with _lock:
        sess = _sessions.get(job_id)
        return sess.last_jpeg if sess else None


def act(job_id: str, args: dict[str, Any]) -> tuple[bool, str]:
    action = str(args.get("action") or "").strip().lower()
    if action not in {"navigate", "snapshot", "click", "click_xy", "type", "press", "wait", "screenshot"}:
        return False, "action must be navigate, snapshot, click, click_xy, type, press, wait, or screenshot"
    try:
        sess = _session(job_id)
        page = sess.page
        if action == "navigate":
            url = str(args.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                return False, "url must start with http:// or https://"
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(600)
            return True, _dump(sess)
        if action == "snapshot" or action == "screenshot":
            return True, _dump(sess)
        if action == "wait":
            seconds = min(15, max(1, int(args.get("seconds") or 2)))
            page.wait_for_timeout(seconds * 1000)
            return True, _dump(sess)
        if action == "press":
            page.keyboard.press(str(args.get("key") or "Enter"))
            page.wait_for_timeout(400)
            return True, _dump(sess)
        if action == "click_xy":
            x = float(args.get("x") or 0)
            y = float(args.get("y") or 0)
            px = max(0.0, min(1279.0, x / 1000.0 * 1280.0))
            py = max(0.0, min(719.0, y / 1000.0 * 720.0))
            page.mouse.click(px, py)
            page.wait_for_timeout(500)
            return True, _dump(sess)
        ref = args.get("ref")
        if ref is None:
            return False, "ref is required for click/type — snapshot first, or use click_xy"
        idx = int(ref)
        if action == "click":
            ok = page.evaluate(_CLICK_JS, idx)
            if not ok:
                return False, "no element at that ref; snapshot again or click_xy"
            page.wait_for_timeout(600)
            return True, _dump(sess)
        if action == "type":
            text = str(args.get("text") or "")
            ok = page.evaluate(_TYPE_JS, {"idx": idx, "text": text})
            if not ok:
                return False, "no element at that ref; snapshot again"
            page.wait_for_timeout(200)
            return True, _dump(sess)
        return False, "unhandled action"
    except Exception as exc:
        log.exception("browser action failed job=%s action=%s", job_id, action)
        return False, f"browser error: {exc}"
