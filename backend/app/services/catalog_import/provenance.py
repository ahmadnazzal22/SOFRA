"""Provenance helpers shared by the partner API and the importer.

The rule is one-directional: an import may create and update the fields the
source actually owns, but the moment a human edits a record through the partner
dashboard that record is marked, and every later import treats it as protected
(the plan turns those into ``conflict`` actions instead of updates).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def mark_manually_edited(record: Any) -> None:
    """Stamp a catalog row as human-edited.

    Accepts any ORM object exposing ``manually_edited_at``; rows created outside
    an import (for example a brand-new branch typed in the dashboard) get the
    same stamp so provenance is uniform.
    """
    record.manually_edited_at = datetime.now(timezone.utc)


def was_manually_edited(record: Any) -> bool:
    return getattr(record, "manually_edited_at", None) is not None
