"""Translation memory for catalog English content.

Machine translation is a *reviewable artifact*, not a side effect of the parser:
the parser always produces ``name_en=None``, and this module re-applies the
reviewed English values from a checked-in translation memory (TM) keyed by the
stable item key.

Why a TM instead of writing English during parsing:

* rerunning the pipeline never loses translations;
* every entry carries its provenance (method, model, timestamp, review status);
* a reviewer can correct one entry without touching the parser or the source;
* the Arabic source value is never modified — the TM is additive.

The TM file is JSON::

    {
      "schema_version": 1,
      "generated_at": "2026-11-16T00:00:00Z",
      "source_id": "rank_compiled_menus",
      "entries": {
        "item:...": {
          "name_en": "...",
          "description_en": "...",
          "method": "google_translate_free",
          "review_status": "pending_review",
          "translated_at": "2026-11-16T00:00:00Z"
        }
      }
    }

Only entries present in the TM are applied; an item without an entry keeps a
``None`` English value, which the publication gate already refuses.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

TRANSLATION_SCHEMA_VERSION = 1
REVIEW_STATUSES = ("pending_review", "reviewed", "rejected")

# .../backend/app/services/catalog_ingestion/translations.py -> repository root
def _repository_root() -> Path:
    for candidate in Path(__file__).resolve().parents:
        if (
            (candidate / "backend").is_dir()
            and (
                (candidate / "data" / "translations" / "en_catalog.json").is_file()
                or (candidate / "DATA" / "translations" / "en_catalog.json").is_file()
            )
        ):
            return candidate
    return Path(__file__).resolve().parents[4]


DEFAULT_TRANSLATION_MEMORY = (
    _repository_root() / "data" / "translations" / "en_catalog.json"
)


@dataclass(frozen=True)
class TranslationEntry:
    name_en: str
    description_en: str | None
    method: str
    review_status: str
    translated_at: str

    def __post_init__(self) -> None:
        if not self.name_en.strip():
            raise ValueError("A translation entry needs a non-empty name_en.")
        if self.review_status not in REVIEW_STATUSES:
            raise ValueError(
                f"Unknown review status {self.review_status!r}; "
                f"expected one of {REVIEW_STATUSES}."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name_en": self.name_en,
            "description_en": self.description_en,
            "method": self.method,
            "review_status": self.review_status,
            "translated_at": self.translated_at,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> TranslationEntry:
        return cls(
            name_en=str(payload["name_en"]),
            description_en=payload.get("description_en"),
            method=str(payload.get("method", "unknown")),
            review_status=str(payload.get("review_status", "pending_review")),
            translated_at=str(payload.get("translated_at", "")),
        )


@dataclass(frozen=True)
class TranslationMemory:
    entries: Mapping[str, TranslationEntry]
    schema_version: int = TRANSLATION_SCHEMA_VERSION

    @classmethod
    def empty(cls) -> TranslationMemory:
        return cls(entries={})

    @classmethod
    def load(cls, path: str | Path | None = None) -> TranslationMemory:
        target = Path(path) if path else DEFAULT_TRANSLATION_MEMORY
        if not target.is_file():
            return cls.empty()
        payload = json.loads(target.read_text(encoding="utf-8"))
        if payload.get("schema_version") != TRANSLATION_SCHEMA_VERSION:
            raise ValueError(
                "Unsupported translation memory schema_version: "
                f"{payload.get('schema_version')!r}"
            )
        entries = {
            key: TranslationEntry.from_dict(value)
            for key, value in (payload.get("entries") or {}).items()
        }
        return cls(entries=entries)

    def save(self, path: str | Path, *, source_id: str, generated_at: str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": self.schema_version,
            "source_id": source_id,
            "generated_at": generated_at,
            "entries": {
                key: entry.to_dict() for key, entry in sorted(self.entries.items())
            },
        }
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return target


@dataclass(frozen=True)
class TranslationStats:
    total_items: int
    translated: int
    missing: int
    reviewed: int
    pending_review: int

    def to_dict(self) -> dict[str, int]:
        return {
            "total_items": self.total_items,
            "translated": self.translated,
            "missing": self.missing,
            "reviewed": self.reviewed,
            "pending_review": self.pending_review,
        }


def apply_translations(dataset: Any, memory: TranslationMemory):
    """Return (dataset with English content, stats).

    Arabic values, prices and identity fields are never modified: only
    ``name_en``/``description_en`` are filled, and only from the TM.
    """

    items = []
    translated = 0
    reviewed = 0
    pending = 0
    for item in dataset.items:
        entry = memory.entries.get(item.key)
        if entry is None:
            items.append(item)
            continue
        items.append(
            replace(
                item,
                name_en=entry.name_en,
                description_en=entry.description_en,
            )
        )
        translated += 1
        if entry.review_status == "reviewed":
            reviewed += 1
        elif entry.review_status == "pending_review":
            pending += 1
    stats = TranslationStats(
        total_items=len(dataset.items),
        translated=translated,
        missing=len(dataset.items) - translated,
        reviewed=reviewed,
        pending_review=pending,
    )
    return replace(dataset, items=tuple(items)), stats


def build_memory_from_entries(entries: Mapping[str, Mapping[str, Any]]) -> TranslationMemory:
    return TranslationMemory(
        entries={
            key: TranslationEntry.from_dict(value)
            for key, value in entries.items()
            if (value.get("name_en") or "").strip()
        }
    )
