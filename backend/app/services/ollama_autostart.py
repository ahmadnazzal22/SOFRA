"""Best-effort local Ollama auto-start for the developer/test stack.

The assistant provider only talks to a loopback Ollama. On this machine
Ollama is a user application (not a Windows service), so after a reboot or
a manual stop the backend would answer every chat turn with errors until
someone started Ollama by hand. ``ensure_ollama_running`` closes that gap:

* if the configured loopback endpoint already answers ``/api/tags`` it
  returns ``"already_running"`` and spawns nothing;
* otherwise, when ``SOFRA_OLLAMA_AUTOSTART`` is not explicitly disabled, it
  launches ``ollama serve`` detached (only when the binary is found on
  ``PATH`` or in the standard per-user install location) and waits briefly
  for readiness, returning ``"started"`` or ``"failed"``.

It never raises: a missing binary, a non-loopback URL, or a slow start must
not block backend startup. Auto-start is therefore recorded mainly for the
operator log. Production deployments that supervise Ollama themselves can
set ``SOFRA_OLLAMA_AUTOSTART=false`` to opt out entirely.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

_FALSE_VALUES = {"0", "false", "no", "off", ""}
_READY_TIMEOUT_SECONDS = 20.0
_POLL_INTERVAL_SECONDS = 1.0


def _autostart_enabled() -> bool:
    return os.getenv("SOFRA_OLLAMA_AUTOSTART", "true").strip().lower() not in _FALSE_VALUES - {""} | {"0"}


def _loopback_base_url() -> str:
    raw = os.getenv("SOFRA_OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip()
    parsed = urlsplit(raw)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
    ):
        return ""
    try:
        port = parsed.port
    except ValueError:
        return ""
    if not port:
        return ""
    return f"http://{parsed.netloc}"


def _is_answering(base_url: str) -> bool:
    try:
        request = urllib.request.Request(
            f"{base_url}/api/tags", headers={"Accept": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read(64 * 1024).decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False
    return isinstance(payload, dict) and isinstance(payload.get("models"), list)


def _find_ollama_binary() -> str:
    found = shutil.which("ollama")
    if found:
        return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
    ]
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return str(candidate)
    return ""


def ensure_ollama_running() -> str:
    """Return ``already_running`` | ``started`` | ``failed`` | ``disabled`` | ``skipped``.

    Never raises; the backend must start even when Ollama cannot.
    """
    try:
        if not _autostart_enabled():
            logger.info("ollama.autostart_disabled")
            return "disabled"
        base_url = _loopback_base_url()
        if not base_url:
            logger.info("ollama.autostart_skipped_non_loopback")
            return "skipped"
        if _is_answering(base_url):
            logger.info("ollama.already_running base_url=%s", base_url)
            return "already_running"
        binary = _find_ollama_binary()
        if not binary:
            logger.warning("ollama.autostart_binary_not_found")
            return "failed"
        creationflags = 0
        if sys.platform == "win32":
            # Detached from this console so closing the backend window does
            # not kill the model server, and it survives backend restarts.
            creationflags = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            )
        subprocess.Popen(
            [binary, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        deadline = time.monotonic() + _READY_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if _is_answering(base_url):
                logger.info("ollama.autostart_started base_url=%s", base_url)
                return "started"
            time.sleep(_POLL_INTERVAL_SECONDS)
        logger.warning("ollama.autostart_not_ready base_url=%s", base_url)
        return "failed"
    except Exception:  # noqa: BLE001 - startup must never fail because of this
        logger.warning("ollama.autostart_error", exc_info=True)
        return "failed"
