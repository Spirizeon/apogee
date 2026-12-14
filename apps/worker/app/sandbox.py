from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

from app.config import settings

log = logging.getLogger("apogee-worker")

SANDBOX_BIN = "/usr/local/gcp/bin/sandbox"
CODE_TIMEOUT_S = 20
PAGE_TIMEOUT_S = 25
OUTPUT_LIMIT = 8_000


def _sandbox_cmd() -> str | None:
    if Path(SANDBOX_BIN).is_file():
        return SANDBOX_BIN
    return shutil.which("sandbox")


def sandbox_available() -> bool:
    return _sandbox_cmd() is not None


def _python() -> str:
    for candidate in ("/usr/local/bin/python3", "/usr/bin/python3"):
        if Path(candidate).is_file():
            return candidate
    found = shutil.which("python3")
    return found or "python3"


def _truncate(text: str) -> str:
    text = text.strip()
    if len(text) <= OUTPUT_LIMIT:
        return text
    return text[:OUTPUT_LIMIT] + "\n…[truncated]"


def _run(cmd: list[str], timeout: int) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"
    except OSError as exc:
        return False, f"failed to start: {exc}"
    out = _truncate((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else ""))
    if proc.returncode != 0:
        return False, out or f"exit {proc.returncode}"
    return True, out or "(no output)"


def run_code(code: str) -> tuple[bool, str]:
    code = textwrap.dedent(code).strip()
    if not code:
        return False, "empty code"
    if len(code) > 20_000:
        return False, "code too large"

    with tempfile.TemporaryDirectory(prefix="apogee-code-") as tmp:
        work = Path(tmp)
        script = work / "main.py"
        script.write_text(code, encoding="utf-8")
        bin_path = _sandbox_cmd()
        if bin_path:
            cmd = [
                bin_path,
                "do",
                "--mount",
                f"type=bind,source={work},destination=/work,readonly",
                "--",
                _python(),
                "/work/main.py",
            ]
            return _run(cmd, CODE_TIMEOUT_S)
        if settings.apogee_allow_local_sandbox:
            log.warning("sandbox binary missing; running code on host (dev only)")
            return _run(["python3", str(script)], CODE_TIMEOUT_S)
        return False, "Cloud Run sandbox is not available on this instance"


def read_page(url: str) -> tuple[bool, str]:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        return False, "url must start with http:// or https://"
    if len(url) > 2000:
        return False, "url too long"

    dumped = chromium_dump(url)
    if dumped[0]:
        return dumped

    fetch = textwrap.dedent(
        r"""
        import sys, urllib.request
        url = sys.argv[1]
        req = urllib.request.Request(url, headers={"User-Agent": "ApogeeBot/0.1"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(500_000)
        text = raw.decode("utf-8", errors="replace")
        # crude tag strip for HTML
        if "<" in text[:200].lower():
            import re
            text = re.sub(r"(?is)<script.*?>.*?</script>", " ", text)
            text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
            text = re.sub(r"(?is)<[^>]+>", " ", text)
        print(" ".join(text.split()))
        """
    ).strip()

    with tempfile.TemporaryDirectory(prefix="apogee-page-") as tmp:
        work = Path(tmp)
        script = work / "fetch.py"
        script.write_text(fetch, encoding="utf-8")
        bin_path = _sandbox_cmd()
        if bin_path:
            cmd = [
                bin_path,
                "do",
                "--allow-egress",
                "--mount",
                f"type=bind,source={work},destination=/work,readonly",
                "--",
                _python(),
                "/work/fetch.py",
                url,
            ]
            return _run(cmd, PAGE_TIMEOUT_S)

        chromium = shutil.which("chromium") or shutil.which("chromium-browser")
        if chromium and settings.apogee_allow_local_sandbox:
            cmd = [
                chromium,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--dump-dom",
                url,
            ]
            return _run(cmd, PAGE_TIMEOUT_S)

        if settings.apogee_allow_local_sandbox:
            log.warning("sandbox binary missing; fetching page on host (dev only)")
            env_url = url  # captured by write
            script.write_text(fetch, encoding="utf-8")
            return _run(["python3", str(script), env_url], PAGE_TIMEOUT_S)
        return False, "Cloud Run sandbox is not available on this instance"


def chromium_dump(url: str) -> tuple[bool, str]:
    """Optional Chromium path when the binary is in the worker image and sandbox exists."""
    chromium = "/usr/bin/chromium"
    if not Path(chromium).exists():
        chromium = shutil.which("chromium") or shutil.which("chromium-browser") or ""
    bin_path = _sandbox_cmd()
    if not bin_path or not chromium:
        return False, "chromium not available in sandbox"
    cmd = [
        bin_path,
        "do",
        "--allow-egress",
        "--",
        chromium,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--dump-dom",
        url,
    ]
    ok, html = _run(cmd, PAGE_TIMEOUT_S)
    if not ok:
        return ok, html
    import re

    text = re.sub(r"(?is)<script.*?>.*?</script>", " ", html)
    text = re.sub(r"(?is)<style.*?>.*?</style>", " ", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    return True, _truncate(" ".join(text.split()))
