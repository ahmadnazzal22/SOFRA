"""Local backend startup: loads backend/.env (gitignored) then runs uvicorn."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load project-local, gitignored .env file
env_path = Path(__file__).resolve().parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path, override=False)
else:
    raise RuntimeError(f"Missing {env_path} — Backend cannot start without configuration.")

import uvicorn  # noqa: E402

uvicorn.run("app.main:app", host="127.0.0.1", port=8002)
