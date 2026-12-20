"""SOFRA backend package.

Loading the local `.env` here (rather than in a specific entrypoint) means the
documented developer commands — `uvicorn app.main:app`, scripts and tests — all
see the same configuration. It never overrides variables that are already set,
and it is a no-op when the file is absent, so deployments are unaffected.
"""

from app.core.env_loader import load_local_env as _load_local_env

_load_local_env()

del _load_local_env
