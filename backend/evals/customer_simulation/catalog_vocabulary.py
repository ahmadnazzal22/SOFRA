"""Read-only vocabulary loaded from the isolated ``sofra_test`` catalog."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Brand, Category, Item
from app.services.assistant_nlu import normalize_text


@dataclass(frozen=True)
class CatalogVocabulary:
    item_names: tuple[str, ...]
    brand_names: tuple[str, ...]
    category_names: tuple[str, ...]

    def mentioned_items(self, text: str) -> list[str]:
        normalized = normalize_text(text)
        found: list[str] = []
        for name in self.item_names:
            needle = normalize_text(name)
            if len(needle) >= 3 and needle in normalized:
                found.append(name)
        return _longest_first(found)

    def mentioned_brands(self, text: str) -> list[str]:
        normalized = normalize_text(text)
        found: list[str] = []
        for name in self.brand_names:
            needle = normalize_text(name)
            if len(needle) >= 3 and needle in normalized:
                found.append(name)
        return _longest_first(found)

    def mentioned_categories(self, text: str) -> list[str]:
        normalized = normalize_text(text)
        found: list[str] = []
        for name in self.category_names:
            needle = normalize_text(name)
            if len(needle) >= 3 and needle in normalized:
                found.append(name)
        return _longest_first(found)

    def all_mentions(self, text: str) -> list[str]:
        return _longest_first(
            self.mentioned_items(text)
            + self.mentioned_brands(text)
            + self.mentioned_categories(text)
        )


def _longest_first(values: list[str]) -> list[str]:
    ordered = sorted(set(values), key=len, reverse=True)
    kept: list[str] = []
    for value in ordered:
        if not any(value != other and value in other for other in ordered):
            kept.append(value)
    return kept


_PRICE_PATTERN = re.compile(
    r"(?<!\d)(\d+(?:[.,]\d{1,3})?)\s*(?:دينار|دنانير|دينارا|jod|jd)",
    re.IGNORECASE,
)


def mentioned_prices(text: str) -> list[float]:
    return [float(value.replace(",", ".")) for value in _PRICE_PATTERN.findall(text)]


def load_vocabulary(session: Session) -> CatalogVocabulary:
    items = tuple(
        sorted(
            {
                name
                for name in session.scalars(
                    select(Item.name).where(Item.is_active.is_(True))
                ).all()
                if name
            }
        )
    )
    brands = tuple(
        sorted(
            {
                name
                for name in session.scalars(
                    select(Brand.name).where(Brand.is_test_data.is_(True))
                ).all()
                if name
            }
        )
    )
    categories = tuple(
        sorted(
            {
                name
                for name in session.scalars(
                    select(Category.name).where(Category.is_active.is_(True))
                ).all()
                if name
            }
        )
    )
    return CatalogVocabulary(
        item_names=items,
        brand_names=brands,
        category_names=categories,
    )
