"""Minimal local `.env` loader (stdlib only).

The backend reads its configuration from the process environment. On developer
machines that environment normally comes from an exported shell session, which
is easy to lose across terminals. This loader fills the gaps from
``backend/.env`` so the documented ``uvicorn app.main:app`` workflow works
without an extra dependency.

Behaviour that keeps production predictable:

* variables already present in the process environment always win;
* a missing or unreadable file is a no-op;
* only the backend-local file is read (never the repository root);
* values never get logged, and malformed lines are skipped.

The file itself is Git-ignored (``.env*`` in the repository ``.gitignore``).
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def _parse_line(raw: str) -> tuple[str, str] | None:
    line = raw.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[len("export ") :].strip()
    key, separator, value = line.partition("=")
    key = key.strip()
    if not separator or not key:
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return key, value


def load_local_env(path: Path | None = None) -> int:
    """Load ``KEY=value`` pairs into ``os.environ`` without overriding it.

    Returns the number of variables actually added, which is useful in tests and
    for a quiet startup log line.
    """

    source = path or _ENV_PATH
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return 0

    added = 0
    for raw in text.splitlines():
        parsed = _parse_line(raw)
        if parsed is None:
            continue
        key, value = parsed
        if key in os.environ:
            continue
        os.environ[key] = value
        added += 1
    return added
