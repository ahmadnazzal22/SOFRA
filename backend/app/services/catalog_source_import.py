from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceImportBatch,
    SourceMenu,
    SourceRestaurant,
)

PARSER_VERSION = "2"
_NAMESPACE = uuid.UUID("4f416312-a752-48c1-8c76-b806a624cc25")
_DIGIT_TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_MONEY_PATTERN = re.compile(r"([0-9٠-٩]+(?:[.,٫][0-9٠-٩]+)?)\s*دينار\s*أردني")
_BULLET_PATTERN = re.compile(r"^\s*-\s+\*\*(.{1,512}?)\*\*(.*)$")


@dataclass(frozen=True)
class ParsedRestaurant:
    id: uuid.UUID
    source_line: int
    name: str
    review_flags: tuple[str, ...]
    hours_proposal_type: str | None
    hours_proposal: tuple[dict[str, object], ...] | None


@dataclass(frozen=True)
class ParsedMenu:
    id: uuid.UUID
    restaurant_id: uuid.UUID
    source_line: int
    name: str


@dataclass
class ParsedItem:
    id: uuid.UUID
    restaurant_id: uuid.UUID
    menu_id: uuid.UUID | None
    source_line: int
    source_end_line: int
    source_label: str | None
    source_body: str
    source_raw: str
    source_record_sha256: str
    price_amount: Decimal | None
    currency: str | None
    price_source_text: str | None
    price_parse_status: str
    review_status: str
    review_flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ParsedSource:
    source_id: str
    source_path: str
    source_sha256: str
    source_content: str
    batch_id: uuid.UUID
    restaurants: tuple[ParsedRestaurant, ...]
    menus: tuple[ParsedMenu, ...]
    items: tuple[ParsedItem, ...]
    unparsed_nonempty_lines: tuple[int, ...]


@dataclass(frozen=True)
class ImportResult:
    batch_id: uuid.UUID
    inserted: bool
    restaurant_count: int
    menu_count: int
    item_count: int


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^\w]+", "", normalized, flags=re.UNICODE)


def _price_from_body(
    body: str,
) -> tuple[Decimal | None, str | None, str, str | None]:
    matches = list(_MONEY_PATTERN.finditer(body))
    if not matches:
        return None, None, "missing", None

    match = matches[0]
    source_text = " ".join(match.group(0).split())
    numeric_text = match.group(1).translate(_DIGIT_TRANSLATION).replace(",", ".")
    try:
        amount = Decimal(numeric_text)
    except InvalidOperation:
        return None, None, "invalid", source_text
    if amount <= 0 or amount.as_tuple().exponent < -3 or amount >= Decimal("10000000"):
        return None, None, "invalid", source_text
    return amount, "JOD", "parsed", source_text


def _propose_hours(
    source_name: str, item_text: str
) -> tuple[str | None, tuple[dict[str, object], ...] | None]:
    text = unicodedata.normalize("NFKC", f"{source_name} {item_text}").casefold()
    patterns = (
        ("breakfast_bakery", r"مناقيش|فطور|أفران|افران|مخبز", "07:00", "23:00"),
        ("burger_pizza", r"برجر|برغر|بيتزا", "11:00", "01:00"),
        ("grill", r"مشاوي|كباب|شقف", "12:00", "00:00"),
        ("shawarma_fast_food", r"شاورما|بروستد|زنجر|كرسبي", "10:00", "02:00"),
        ("nightlife", r"سهرة|سهرات", "11:00", "03:00"),
    )
    scores = [
        (len(re.findall(pattern, text)), key, opens_at, closes_at)
        for key, pattern, opens_at, closes_at in patterns
    ]
    score, proposal_type, opens_at, closes_at = max(scores, default=(0, "", "", ""))
    if score == 0:
        return None, None
    proposal = tuple(
        {
            "day_of_week": day,
            "opens_at": opens_at,
            "closes_at": closes_at,
            "overnight": closes_at <= opens_at,
            "confirmed": False,
        }
        for day in range(7)
    )
    return proposal_type, proposal


def parse_catalog_source(source_path: str, content: str) -> ParsedSource:
    source_id = hashlib.sha256(source_path.encode("utf-8")).hexdigest()
    source_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    batch_id = uuid.uuid5(_NAMESPACE, f"{source_id}:{source_sha256}:{PARSER_VERSION}")

    restaurants: list[ParsedRestaurant] = []
    menus: list[ParsedMenu] = []
    items: list[ParsedItem] = []
    unparsed: list[int] = []
    current_restaurant: ParsedRestaurant | None = None
    current_menu: ParsedMenu | None = None
    pending_item: tuple[int, list[str], ParsedRestaurant, ParsedMenu | None] | None = (
        None
    )

    def finish_item() -> None:
        nonlocal pending_item
        if pending_item is None:
            return
        start_line, raw_lines, restaurant, menu = pending_item
        raw = "\n".join(raw_lines)
        first_line = raw_lines[0]
        match = _BULLET_PATTERN.match(first_line)
        source_label = match.group(1).strip().rstrip(":").strip() if match else None
        body_lines = ([match.group(2).strip()] if match else []) + raw_lines[1:]
        body = "\n".join(line.strip() for line in body_lines).strip()
        price, currency, price_status, price_text = _price_from_body(body)
        flags: list[str] = []
        if source_label is None:
            flags.append("missing_source_label")
        if price_status == "missing":
            flags.append("missing_price")
        elif price_status == "invalid":
            flags.append("invalid_price")
        elif price is not None and price.as_tuple().exponent < -3:
            flags.append("unsupported_price_precision")
        items.append(
            ParsedItem(
                id=uuid.uuid5(batch_id, f"item:{start_line}"),
                restaurant_id=restaurant.id,
                menu_id=menu.id if menu else None,
                source_line=start_line,
                source_end_line=start_line + len(raw_lines) - 1,
                source_label=source_label,
                source_body=body,
                source_raw=raw,
                source_record_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                price_amount=price,
                currency=currency,
                price_source_text=price_text,
                price_parse_status=price_status,
                review_status=(
                    "incomplete" if price_status != "parsed" else "needs_review"
                ),
                review_flags=flags,
            )
        )
        pending_item = None

    for line_number, line in enumerate(content.splitlines(), start=1):
        if line.startswith("## ") and not line.startswith("### "):
            finish_item()
            name = line[3:].strip()
            current_restaurant = ParsedRestaurant(
                id=uuid.uuid5(batch_id, f"restaurant:{line_number}"),
                source_line=line_number,
                name=name,
                review_flags=(
                    "branch_identity_missing",
                    "address_missing",
                    "coordinates_missing",
                    "contact_missing",
                    "confirmed_hours_missing",
                    "structured_categories_missing",
                    "branch_availability_missing",
                ),
                hours_proposal_type=None,
                hours_proposal=None,
            )
            restaurants.append(current_restaurant)
            current_menu = None
        elif line.startswith("### ") and current_restaurant is not None:
            finish_item()
            current_menu = ParsedMenu(
                id=uuid.uuid5(batch_id, f"menu:{line_number}"),
                restaurant_id=current_restaurant.id,
                source_line=line_number,
                name=line[4:].strip(),
            )
            menus.append(current_menu)
        elif line.lstrip().startswith("- ") and current_restaurant is not None:
            finish_item()
            pending_item = (
                line_number,
                [line],
                current_restaurant,
                current_menu,
            )
        elif pending_item is not None and line.strip():
            pending_item[1].append(line)
        elif line.strip() and not line.startswith("#"):
            unparsed.append(line_number)

    finish_item()
    labels_by_restaurant: dict[uuid.UUID, dict[str, int]] = {}
    bodies_by_restaurant: dict[uuid.UUID, dict[str, int]] = {}
    for item in items:
        if item.source_label:
            label_key = _normalize(item.source_label)
            seen_labels = labels_by_restaurant.setdefault(item.restaurant_id, {})
            if label_key and label_key in seen_labels:
                item.review_flags.append("possible_duplicate_label")
            elif label_key:
                seen_labels[label_key] = item.source_line
        body_key = _normalize(item.source_raw)
        seen_bodies = bodies_by_restaurant.setdefault(item.restaurant_id, {})
        if body_key and body_key in seen_bodies:
            item.review_flags.append("duplicate_source_text")
        elif body_key:
            seen_bodies[body_key] = item.source_line

    item_text_by_restaurant: dict[uuid.UUID, list[str]] = {}
    for item in items:
        item_text_by_restaurant.setdefault(item.restaurant_id, []).append(
            f"{item.source_label or ''} {item.source_body}"
        )
    proposed_restaurants: list[ParsedRestaurant] = []
    for restaurant in restaurants:
        proposal_type, proposal = _propose_hours(
            restaurant.name, " ".join(item_text_by_restaurant[restaurant.id])
        )
        proposed_restaurants.append(
            ParsedRestaurant(
                id=restaurant.id,
                source_line=restaurant.source_line,
                name=restaurant.name,
                review_flags=restaurant.review_flags,
                hours_proposal_type=proposal_type,
                hours_proposal=proposal,
            )
        )
    restaurants = proposed_restaurants

    for restaurant_items in (
        [item for item in items if item.restaurant_id == restaurant.id]
        for restaurant in restaurants
    ):
        for index, item in enumerate(restaurant_items):
            if not item.source_label:
                continue
            normalized = _normalize(item.source_label)
            if len(normalized) < 5:
                continue
            for other in restaurant_items[index + 1 :]:
                other_normalized = _normalize(other.source_label or "")
                if (
                    len(other_normalized) >= 5
                    and normalized != other_normalized
                    and SequenceMatcher(None, normalized, other_normalized).ratio()
                    >= 0.9
                ):
                    item.review_flags.append("similar_label_review")
                    other.review_flags.append("similar_label_review")

    if not restaurants:
        raise ValueError("No restaurant headings were found in the source.")

    return ParsedSource(
        source_id=source_id,
        source_path=source_path,
        source_sha256=source_sha256,
        source_content=content,
        batch_id=batch_id,
        restaurants=tuple(restaurants),
        menus=tuple(menus),
        items=tuple(items),
        unparsed_nonempty_lines=tuple(unparsed),
    )


def persist_catalog_source(session: Session, source: ParsedSource) -> ImportResult:
    batch_id = session.scalar(
        insert(SourceImportBatch)
        .values(
            id=source.batch_id,
            source_id=source.source_id,
            source_path=source.source_path,
            source_sha256=source.source_sha256,
            source_content=source.source_content,
            parser_version=PARSER_VERSION,
            status="imported_needs_review",
            restaurant_count=len(source.restaurants),
            menu_count=len(source.menus),
            item_count=len(source.items),
        )
        .on_conflict_do_nothing(
            index_elements=["source_id", "source_sha256", "parser_version"]
        )
        .returning(SourceImportBatch.id)
    )
    batch_inserted = batch_id is not None
    if batch_id is None:
        batch_id = session.scalar(
            select(SourceImportBatch.id).where(
                SourceImportBatch.source_id == source.source_id,
                SourceImportBatch.source_sha256 == source.source_sha256,
                SourceImportBatch.parser_version == PARSER_VERSION,
            )
        )
        if batch_id is None:
            raise RuntimeError("The import batch conflict could not be resolved.")
    session.flush()
    inserted = batch_inserted
    restaurants = [
        {
            "id": restaurant.id,
            "batch_id": batch_id,
            "source_line": restaurant.source_line,
            "source_name": restaurant.name,
            "review_flags": list(restaurant.review_flags),
            "review_status": "needs_review",
            "hours_proposal_type": restaurant.hours_proposal_type,
            "hours_proposal_status": (
                "proposed" if restaurant.hours_proposal is not None else "not_proposed"
            ),
            "hours_proposal_source": (
                "menu_keyword_heuristic_v1"
                if restaurant.hours_proposal is not None
                else None
            ),
            "hours_proposal": (
                list(restaurant.hours_proposal)
                if restaurant.hours_proposal is not None
                else None
            ),
        }
        for restaurant in source.restaurants
    ]
    menus = [
        {
            "id": menu.id,
            "batch_id": batch_id,
            "restaurant_id": menu.restaurant_id,
            "source_line": menu.source_line,
            "source_name": menu.name,
            "review_status": "needs_review",
        }
        for menu in source.menus
    ]
    items = [
        {
            "id": item.id,
            "batch_id": batch_id,
            "restaurant_id": item.restaurant_id,
            "menu_id": item.menu_id,
            "source_line": item.source_line,
            "source_end_line": item.source_end_line,
            "source_label": item.source_label,
            "source_body": item.source_body,
            "source_raw": item.source_raw,
            "source_record_sha256": item.source_record_sha256,
            "price_amount": item.price_amount,
            "currency": item.currency,
            "price_source_text": item.price_source_text,
            "price_parse_status": item.price_parse_status,
            "review_status": item.review_status,
            "review_flags": item.review_flags,
        }
        for item in source.items
    ]
    for model, records in (
        (SourceRestaurant, restaurants),
        (SourceMenu, menus),
        (SourceCatalogItem, items),
    ):
        if not records:
            continue
        inserted_ids = session.scalars(
            insert(model).values(records).on_conflict_do_nothing().returning(model.id)
        ).all()
        inserted = inserted or bool(inserted_ids)

    restaurant_count = session.scalar(
        select(func.count())
        .select_from(SourceRestaurant)
        .where(SourceRestaurant.batch_id == batch_id)
    )
    menu_count = session.scalar(
        select(func.count())
        .select_from(SourceMenu)
        .where(SourceMenu.batch_id == batch_id)
    )
    item_count = session.scalar(
        select(func.count())
        .select_from(SourceCatalogItem)
        .where(SourceCatalogItem.batch_id == batch_id)
    )
    return ImportResult(
        batch_id=batch_id,
        inserted=inserted,
        restaurant_count=restaurant_count or 0,
        menu_count=menu_count or 0,
        item_count=item_count or 0,
    )
