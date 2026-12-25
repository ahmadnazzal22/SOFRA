"""Enforce assistant conversation retention.

Dry-run by default: it reports how many expired conversations *would* be
deleted.  Deletion requires an explicit opt-in plus the configured database
name, so an operator cannot purge the wrong database by accident.

Usage::

    .venv/Scripts/python.exe -m scripts.purge_assistant_conversations
    SOFRA_ASSISTANT_RETENTION_PURGE=1 SOFRA_RETENTION_CONFIRM_DATABASE=sofra \\
      .venv/Scripts/python.exe -m scripts.purge_assistant_conversations --apply
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_database_url
from app.db.session import create_database_engine
from app.models.assistant import AssistantConversation
from app.services.assistant_conversations import purge_expired_conversations


def _expired_count(session: Session, cutoff: datetime) -> int:
    return int(
        session.scalar(
            select(func.count(AssistantConversation.id)).where(
                AssistantConversation.retention_expires_at <= cutoff
            )
        )
        or 0
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="delete expired conversations instead of only reporting them",
    )
    arguments = parser.parse_args()

    database_url = get_database_url()
    cutoff = datetime.now(timezone.utc)
    if arguments.apply:
        if os.getenv("SOFRA_ASSISTANT_RETENTION_PURGE") != "1":
            raise SystemExit(
                "Set SOFRA_ASSISTANT_RETENTION_PURGE=1 to enable deletion."
            )
        if os.getenv("SOFRA_RETENTION_CONFIRM_DATABASE") != database_url.database:
            raise SystemExit(
                "Database confirmation does not match the configured target."
            )

    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            if arguments.apply:
                deleted = purge_expired_conversations(session, now=cutoff)
                print(f"deleted_expired_conversations={deleted}")
            else:
                print(f"expired_conversations={_expired_count(session, cutoff)}")
                print("dry_run=1 (pass --apply with the documented opt-ins)")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
