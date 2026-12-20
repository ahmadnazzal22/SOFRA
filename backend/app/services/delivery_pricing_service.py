"""Delivery pricing configuration and server-side fee quoting.

Distance comes from PostGIS (``ST_Distance`` on geography, i.e. metres on the
WGS-84 spheroid) between the branch location and the validated delivery point.
A client-supplied distance is never accepted.

Policy resolution order for a branch: active branch policy, then active
store-wide policy, then the active platform policy. If none exists the order is
refused rather than charged a guessed amount.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence

from fastapi import HTTPException, status
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.catalog import Branch
from app.models.delivery_pricing import (
    DeliveryFeeQuote,
    DeliveryFuelPrice,
    DeliveryPricingPolicy,
    DeliveryZone,
)
from app.models.identity import User
from app.models.stores import Store
from app.schemas.delivery_pricing import (
    DeliveryPricingPolicyCreateRequest,
    DeliveryPricingPolicyResponse,
    DeliveryPricingPolicyStatusRequest,
    DeliveryPricingPolicyUpdateRequest,
    DeliveryQuoteResponse,
    DeliveryZoneCreateRequest,
    DeliveryZoneResponse,
    FuelPriceCreateRequest,
    FuelPriceResponse,
)
from app.services.audit import record_event
from app.services.authorization import (
    AuthorizationDenied,
    require_admin,
    require_store_permission,
)
from app.services.delivery_pricing import (
    DeliveryFeeBreakdown,
    DeliveryPricingError,
    DeliveryZoneTerms,
    FuelPriceState,
    calculate_delivery_fee,
)
from app.services.delivery_pricing import (
    DeliveryPricingPolicy as PolicyTerms,
)

MAX_DELIVERY_DISTANCE_M = 150_000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class DeliveryQuote:
    branch: Branch
    policy: DeliveryPricingPolicy | None
    zone: DeliveryZone | None
    distance_m: int
    breakdown: DeliveryFeeBreakdown | None
    fee_source: str
    currency: str


def _require_store(
    session: Session, actor: User, store_id: uuid.UUID, key: str
) -> None:
    try:
        require_store_permission(session, actor, store_id, key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        ) from exc


def get_branch(session: Session, branch_id: uuid.UUID) -> Branch:
    branch = session.scalar(
        select(Branch)
        .join(Store, Store.id == Branch.store_id)
        .where(Branch.id == branch_id)
    )
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return branch


def _branch_store(branch: Branch) -> uuid.UUID:
    return branch.store_id


def _active_policy_query(
    store_id: uuid.UUID, branch_id: uuid.UUID | None, now: datetime
):
    query = select(DeliveryPricingPolicy).where(
        DeliveryPricingPolicy.status == "active",
        (DeliveryPricingPolicy.effective_from.is_(None))
        | (DeliveryPricingPolicy.effective_from <= now),
        (DeliveryPricingPolicy.effective_to.is_(None))
        | (DeliveryPricingPolicy.effective_to > now),
    )
    if branch_id is not None:
        query = query.where(DeliveryPricingPolicy.branch_id == branch_id)
    else:
        query = query.where(
            DeliveryPricingPolicy.branch_id.is_(None),
            DeliveryPricingPolicy.store_id == store_id,
        )
    return query.order_by(DeliveryPricingPolicy.created_at.desc()).limit(1)


def resolve_policy(
    session: Session, branch: Branch, now: datetime | None = None
) -> DeliveryPricingPolicy | None:
    moment = now or _utcnow()
    branch_policy = session.scalar(
        _active_policy_query(branch.store_id, branch.id, moment)
    )
    if branch_policy is not None:
        return branch_policy
    store_policy = session.scalar(_active_policy_query(branch.store_id, None, moment))
    if store_policy is not None:
        return store_policy
    return session.scalar(
        select(DeliveryPricingPolicy)
        .where(
            DeliveryPricingPolicy.status == "active",
            DeliveryPricingPolicy.store_id.is_(None),
            DeliveryPricingPolicy.branch_id.is_(None),
            (DeliveryPricingPolicy.effective_from.is_(None))
            | (DeliveryPricingPolicy.effective_from <= moment),
            (DeliveryPricingPolicy.effective_to.is_(None))
            | (DeliveryPricingPolicy.effective_to > moment),
        )
        .order_by(DeliveryPricingPolicy.created_at.desc())
        .limit(1)
    )


def resolve_zone(
    session: Session, branch: Branch, latitude: float, longitude: float
) -> DeliveryZone | None:
    point = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    return session.scalar(
        select(DeliveryZone)
        .where(
            DeliveryZone.branch_id == branch.id,
            DeliveryZone.is_active.is_(True),
            func.ST_Contains(DeliveryZone.boundary, point),
        )
        .order_by(DeliveryZone.fee_multiplier.desc(), DeliveryZone.name)
        .limit(1)
    )


def current_fuel_price(
    session: Session, fuel_type: str = "diesel", now: datetime | None = None
) -> DeliveryFuelPrice | None:
    moment = now or _utcnow()
    return session.scalar(
        select(DeliveryFuelPrice)
        .where(
            DeliveryFuelPrice.fuel_type == fuel_type,
            DeliveryFuelPrice.effective_from <= moment,
        )
        .order_by(
            DeliveryFuelPrice.effective_from.desc(), DeliveryFuelPrice.created_at.desc()
        )
        .limit(1)
    )


def measure_distance_m(
    session: Session, branch: Branch, latitude: float, longitude: float
) -> int:
    if branch.location is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This branch has no location and cannot quote delivery.",
        )
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The delivery coordinates are out of range.",
        )
    branch_point = cast(Branch.location, Geography(srid=4326))
    delivery_point = cast(
        func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
        Geography(srid=4326),
    )
    distance = session.scalar(
        select(func.ST_Distance(branch_point, delivery_point)).where(
            Branch.id == branch.id
        )
    )
    if distance is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The delivery distance could not be calculated.",
        )
    distance_m = int(round(float(distance)))
    if distance_m > MAX_DELIVERY_DISTANCE_M:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The delivery location is too far away.",
        )
    return distance_m


def _policy_terms(policy: DeliveryPricingPolicy) -> PolicyTerms:
    return PolicyTerms(
        id=policy.id,
        name=policy.name,
        currency=policy.currency,
        base_fee=Decimal(policy.base_fee),
        included_distance_m=policy.included_distance_m,
        per_km_fee=Decimal(policy.per_km_fee),
        min_fee=Decimal(policy.min_fee),
        max_fee=Decimal(policy.max_fee) if policy.max_fee is not None else None,
        free_delivery_threshold=(
            Decimal(policy.free_delivery_threshold)
            if policy.free_delivery_threshold is not None
            else None
        ),
        fuel_reference_price_per_litre=(
            Decimal(policy.fuel_reference_price_per_litre)
            if policy.fuel_reference_price_per_litre is not None
            else None
        ),
        fuel_surcharge_per_km=(
            Decimal(policy.fuel_surcharge_per_km)
            if policy.fuel_surcharge_per_km is not None
            else None
        ),
        fuel_surcharge_cap=(
            Decimal(policy.fuel_surcharge_cap)
            if policy.fuel_surcharge_cap is not None
            else None
        ),
        store_id=policy.store_id,
        branch_id=policy.branch_id,
    )


def _zone_terms(zone: DeliveryZone) -> DeliveryZoneTerms:
    return DeliveryZoneTerms(
        id=zone.id,
        name=zone.name,
        fee_multiplier=Decimal(zone.fee_multiplier),
        min_fee=Decimal(zone.min_fee) if zone.min_fee is not None else None,
        max_fee=Decimal(zone.max_fee) if zone.max_fee is not None else None,
    )


def _record_quote(
    session: Session,
    *,
    branch: Branch,
    customer_id: uuid.UUID | None,
    order_id: uuid.UUID | None,
    policy: DeliveryPricingPolicy | None,
    zone: DeliveryZone | None,
    fuel: DeliveryFuelPrice | None,
    breakdown: DeliveryFeeBreakdown | None,
    distance_m: int | None,
    currency: str,
    status_value: str,
    failure_reason: str | None = None,
) -> None:
    session.add(
        DeliveryFeeQuote(
            order_id=order_id,
            branch_id=branch.id,
            customer_id=customer_id,
            policy_id=policy.id if policy is not None else None,
            zone_id=zone.id if zone is not None else None,
            fuel_price_id=fuel.id if fuel is not None else None,
            currency=currency,
            distance_m=distance_m,
            fee_total=breakdown.total_fee if breakdown is not None else None,
            status=status_value,
            failure_reason=failure_reason,
            breakdown=breakdown.as_dict() if breakdown is not None else None,
        )
    )


def quote(
    session: Session,
    *,
    branch_id: uuid.UUID,
    latitude: float,
    longitude: float,
    subtotal: Decimal,
    customer_id: uuid.UUID | None = None,
    order_id: uuid.UUID | None = None,
    record: bool = True,
    now: datetime | None = None,
) -> DeliveryQuote:
    """Compute the authoritative delivery fee for a branch and address."""
    branch = get_branch(session, branch_id)
    try:
        distance_m = measure_distance_m(session, branch, latitude, longitude)
    except HTTPException as exc:
        if record:
            _record_quote(
                session,
                branch=branch,
                customer_id=customer_id,
                order_id=order_id,
                policy=None,
                zone=None,
                fuel=None,
                breakdown=None,
                distance_m=None,
                currency="JOD",
                status_value="failed",
                failure_reason=str(exc.detail)[:300],
            )
        raise
    if branch.delivery_radius_m is not None and distance_m > branch.delivery_radius_m:
        if record:
            _record_quote(
                session,
                branch=branch,
                customer_id=customer_id,
                order_id=order_id,
                policy=None,
                zone=None,
                fuel=None,
                breakdown=None,
                distance_m=distance_m,
                currency="JOD",
                status_value="failed",
                failure_reason="outside_delivery_radius",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The delivery location is outside this branch's delivery area.",
        )
    policy = resolve_policy(session, branch, now)
    if policy is None:
        if record:
            _record_quote(
                session,
                branch=branch,
                customer_id=customer_id,
                order_id=order_id,
                policy=None,
                zone=None,
                fuel=None,
                breakdown=None,
                distance_m=distance_m,
                currency="JOD",
                status_value="failed",
                failure_reason="pricing_not_configured",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Delivery pricing is not configured for this branch.",
        )
    zone = resolve_zone(session, branch, latitude, longitude)
    fuel = current_fuel_price(session, "diesel", now)
    try:
        breakdown = calculate_delivery_fee(
            policy=_policy_terms(policy),
            distance_m=distance_m,
            subtotal=subtotal,
            fuel=(
                FuelPriceState(
                    record_id=fuel.id,
                    price_per_litre=Decimal(fuel.price_per_litre),
                    effective_from=fuel.effective_from,
                )
                if fuel is not None
                else None
            ),
            zone=_zone_terms(zone) if zone is not None else None,
        )
    except DeliveryPricingError as exc:
        if record:
            _record_quote(
                session,
                branch=branch,
                customer_id=customer_id,
                order_id=order_id,
                policy=policy,
                zone=zone,
                fuel=fuel,
                breakdown=None,
                distance_m=distance_m,
                currency=policy.currency,
                status_value="failed",
                failure_reason=str(exc)[:300],
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The delivery fee could not be calculated.",
        ) from exc
    fee_source = f"policy:{policy.id}"
    if zone is not None:
        fee_source += f":zone:{zone.id}"
    if breakdown.free_delivery_applied:
        fee_source += ":free_delivery"
    if record:
        _record_quote(
            session,
            branch=branch,
            customer_id=customer_id,
            order_id=order_id,
            policy=policy,
            zone=zone,
            fuel=fuel,
            breakdown=breakdown,
            distance_m=distance_m,
            currency=policy.currency,
            status_value="quoted",
        )
    return DeliveryQuote(
        branch=branch,
        policy=policy,
        zone=zone,
        distance_m=distance_m,
        breakdown=breakdown,
        fee_source=fee_source,
        currency=policy.currency,
    )


def quote_response(result: DeliveryQuote) -> DeliveryQuoteResponse:
    if result.breakdown is None:  # pragma: no cover - defensive
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The delivery fee could not be calculated.",
        )
    return DeliveryQuoteResponse(
        branch_id=result.branch.id,
        currency=result.currency,
        distance_m=result.distance_m,
        delivery_fee=result.breakdown.total_fee,
        delivery_fee_before_promotions=result.breakdown.total_fee,
        free_delivery_applied=result.breakdown.free_delivery_applied,
        distance_basis=result.breakdown.distance_basis,
        zone_name=result.zone.name if result.zone is not None else None,
        breakdown=result.breakdown.as_dict(),
    )


def _policy_response(policy: DeliveryPricingPolicy) -> DeliveryPricingPolicyResponse:
    return DeliveryPricingPolicyResponse(
        id=policy.id,
        store_id=policy.store_id,
        branch_id=policy.branch_id,
        name=policy.name,
        currency=policy.currency,
        base_fee=policy.base_fee,
        included_distance_m=policy.included_distance_m,
        per_km_fee=policy.per_km_fee,
        min_fee=policy.min_fee,
        max_fee=policy.max_fee,
        free_delivery_threshold=policy.free_delivery_threshold,
        fuel_reference_price_per_litre=policy.fuel_reference_price_per_litre,
        fuel_surcharge_per_km=policy.fuel_surcharge_per_km,
        fuel_surcharge_cap=policy.fuel_surcharge_cap,
        status=policy.status,
        effective_from=policy.effective_from,
        effective_to=policy.effective_to,
        version=policy.version,
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


def _validate_policy_target(
    session: Session, store_id: uuid.UUID, branch_id: uuid.UUID | None
) -> None:
    if branch_id is None:
        return
    branch_store = session.scalar(select(Branch.store_id).where(Branch.id == branch_id))
    if branch_store is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    if branch_store != store_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The branch does not belong to this store.",
        )


def create_policy(
    session: Session,
    actor: User,
    store_id: uuid.UUID,
    payload: DeliveryPricingPolicyCreateRequest,
) -> DeliveryPricingPolicyResponse:
    _require_store(session, actor, store_id, "delivery.pricing.manage")
    _validate_policy_target(session, store_id, payload.branch_id)
    if payload.activate:
        # Retire any currently active policy for the same scope; uniquely indexed.
        existing = session.scalars(
            select(DeliveryPricingPolicy)
            .where(
                DeliveryPricingPolicy.store_id == store_id,
                DeliveryPricingPolicy.branch_id.is_(None)
                if payload.branch_id is None
                else DeliveryPricingPolicy.branch_id == payload.branch_id,
                DeliveryPricingPolicy.status == "active",
            )
            .with_for_update()
        )
        for row in existing:
            row.status = "archived"
            row.version += 1
    policy = DeliveryPricingPolicy(
        store_id=store_id,
        branch_id=payload.branch_id,
        scope_key="branch" if payload.branch_id else "store",
        name=payload.name.strip(),
        currency=payload.currency,
        base_fee=payload.base_fee,
        included_distance_m=payload.included_distance_m,
        per_km_fee=payload.per_km_fee,
        min_fee=payload.min_fee,
        max_fee=payload.max_fee,
        free_delivery_threshold=payload.free_delivery_threshold,
        fuel_reference_price_per_litre=payload.fuel_reference_price_per_litre,
        fuel_surcharge_per_km=payload.fuel_surcharge_per_km,
        fuel_surcharge_cap=payload.fuel_surcharge_cap,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        status="active" if payload.activate else "draft",
        created_by_user_id=actor.id,
    )
    session.add(policy)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another policy is already active for this scope.",
        ) from exc
    record_event(
        session,
        "delivery.policy_created",
        actor_user_id=actor.id,
        details={
            "policy_id": str(policy.id),
            "store_id": str(store_id),
            "branch_id": str(payload.branch_id) if payload.branch_id else None,
            "status": policy.status,
        },
    )
    return _policy_response(policy)


def update_policy(
    session: Session,
    actor: User,
    policy_id: uuid.UUID,
    payload: DeliveryPricingPolicyUpdateRequest,
) -> DeliveryPricingPolicyResponse:
    policy = session.scalar(
        select(DeliveryPricingPolicy)
        .where(DeliveryPricingPolicy.id == policy_id)
        .with_for_update()
    )
    if policy is None:
        raise HTTPException(status_code=404, detail="Pricing policy not found.")
    if policy.store_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform policies are managed by SOFRA administration.",
        )
    _require_store(session, actor, policy.store_id, "delivery.pricing.manage")
    if policy.version != payload.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This policy changed since it was loaded. Refresh and retry.",
        )
    updates = payload.model_dump(exclude_unset=True, exclude={"version"})
    for key, value in updates.items():
        setattr(policy, key, value)
    if policy.max_fee is not None and policy.max_fee < policy.min_fee:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="max_fee must be at least min_fee.",
        )
    if (
        policy.fuel_surcharge_per_km is not None
        and policy.fuel_reference_price_per_litre is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A fuel surcharge requires a reference fuel price.",
        )
    policy.version += 1
    session.flush()
    record_event(
        session,
        "delivery.policy_updated",
        actor_user_id=actor.id,
        details={"policy_id": str(policy.id), "fields": sorted(updates)},
    )
    return _policy_response(policy)


def set_policy_status(
    session: Session,
    actor: User,
    policy_id: uuid.UUID,
    payload: DeliveryPricingPolicyStatusRequest,
) -> DeliveryPricingPolicyResponse:
    policy = session.scalar(
        select(DeliveryPricingPolicy)
        .where(DeliveryPricingPolicy.id == policy_id)
        .with_for_update()
    )
    if policy is None:
        raise HTTPException(status_code=404, detail="Pricing policy not found.")
    if policy.store_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform policies are managed by SOFRA administration.",
        )
    _require_store(session, actor, policy.store_id, "delivery.pricing.manage")
    previous = policy.status
    policy.status = payload.status
    policy.version += 1
    session.flush()
    record_event(
        session,
        "delivery.policy_status_changed",
        actor_user_id=actor.id,
        details={
            "policy_id": str(policy.id),
            "previous_status": previous,
            "new_status": payload.status,
            "reason": payload.reason,
        },
    )
    return _policy_response(policy)


def list_policies(
    session: Session, actor: User, store_id: uuid.UUID
) -> list[DeliveryPricingPolicyResponse]:
    _require_store(session, actor, store_id, "delivery.pricing.read")
    rows = session.scalars(
        select(DeliveryPricingPolicy)
        .where(DeliveryPricingPolicy.store_id == store_id)
        .order_by(DeliveryPricingPolicy.created_at.desc())
    )
    return [_policy_response(row) for row in rows]


def create_zone(
    session: Session,
    actor: User,
    branch_id: uuid.UUID,
    payload: DeliveryZoneCreateRequest,
) -> DeliveryZoneResponse:
    branch = get_branch(session, branch_id)
    _require_store(session, actor, branch.store_id, "delivery.pricing.manage")
    boundary = func.ST_SetSRID(
        func.ST_GeomFromGeoJSON(json.dumps(payload.boundary)), 4326
    )
    zone = DeliveryZone(
        branch_id=branch.id,
        name=payload.name.strip(),
        boundary=boundary,
        fee_multiplier=payload.fee_multiplier,
        min_fee=payload.min_fee,
        max_fee=payload.max_fee,
        is_active=payload.is_active,
        created_by_user_id=actor.id,
    )
    session.add(zone)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A zone with this name already exists for the branch.",
        ) from exc
    record_event(
        session,
        "delivery.zone_created",
        actor_user_id=actor.id,
        details={"zone_id": str(zone.id), "branch_id": str(branch.id)},
    )
    return zone_response(session, zone)


def zone_response(session: Session, zone: DeliveryZone) -> DeliveryZoneResponse:
    geometry = session.scalar(
        select(func.ST_AsGeoJSON(DeliveryZone.boundary)).where(
            DeliveryZone.id == zone.id
        )
    )
    return DeliveryZoneResponse(
        id=zone.id,
        branch_id=zone.branch_id,
        name=zone.name,
        boundary=json.loads(geometry) if geometry else {},
        fee_multiplier=zone.fee_multiplier,
        min_fee=zone.min_fee,
        max_fee=zone.max_fee,
        is_active=zone.is_active,
        created_at=zone.created_at,
    )


def list_zones(
    session: Session, actor: User, branch_id: uuid.UUID
) -> list[DeliveryZoneResponse]:
    branch = get_branch(session, branch_id)
    _require_store(session, actor, branch.store_id, "delivery.pricing.read")
    rows = session.scalars(
        select(DeliveryZone)
        .where(DeliveryZone.branch_id == branch.id)
        .order_by(DeliveryZone.name)
    )
    return [zone_response(session, zone) for zone in rows]


def set_zone_active(
    session: Session, actor: User, zone_id: uuid.UUID, active: bool
) -> DeliveryZoneResponse:
    zone = session.scalar(
        select(DeliveryZone).where(DeliveryZone.id == zone_id).with_for_update()
    )
    if zone is None:
        raise HTTPException(status_code=404, detail="Delivery zone not found.")
    branch = get_branch(session, zone.branch_id)
    _require_store(session, actor, branch.store_id, "delivery.pricing.manage")
    zone.is_active = active
    session.flush()
    record_event(
        session,
        "delivery.zone_updated",
        actor_user_id=actor.id,
        details={"zone_id": str(zone.id), "is_active": active},
    )
    return zone_response(session, zone)


def _fuel_response(row: DeliveryFuelPrice) -> FuelPriceResponse:
    return FuelPriceResponse(
        id=row.id,
        fuel_type=row.fuel_type,
        price_per_litre=row.price_per_litre,
        previous_price_per_litre=row.previous_price_per_litre,
        effective_from=row.effective_from,
        reason=row.reason,
        created_at=row.created_at,
    )


def record_fuel_price(
    session: Session, actor: User, payload: FuelPriceCreateRequest
) -> FuelPriceResponse:
    try:
        require_admin(actor)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only SOFRA administration may update the fuel price.",
        ) from exc
    effective_from = payload.effective_from or _utcnow()
    if effective_from.tzinfo is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="effective_from must include a timezone.",
        )
    previous = session.scalar(
        select(DeliveryFuelPrice)
        .where(DeliveryFuelPrice.fuel_type == payload.fuel_type)
        .order_by(
            DeliveryFuelPrice.effective_from.desc(),
            DeliveryFuelPrice.created_at.desc(),
        )
        .limit(1)
    )
    row = DeliveryFuelPrice(
        fuel_type=payload.fuel_type,
        price_per_litre=payload.price_per_litre,
        previous_price_per_litre=(
            previous.price_per_litre if previous is not None else None
        ),
        effective_from=effective_from,
        reason=payload.reason.strip(),
        created_by_user_id=actor.id,
    )
    session.add(row)
    session.flush()
    record_event(
        session,
        "delivery.fuel_price_recorded",
        actor_user_id=actor.id,
        details={
            "fuel_type": row.fuel_type,
            "previous_price": (
                str(previous.price_per_litre) if previous is not None else None
            ),
            "new_price": str(row.price_per_litre),
            "effective_from": effective_from.isoformat(),
            "reason": row.reason,
        },
    )
    return _fuel_response(row)


def list_fuel_prices(session: Session, limit: int = 50) -> list[FuelPriceResponse]:
    rows = session.scalars(
        select(DeliveryFuelPrice)
        .order_by(
            DeliveryFuelPrice.effective_from.desc(),
            DeliveryFuelPrice.created_at.desc(),
        )
        .limit(limit)
    )
    return [_fuel_response(row) for row in rows]


def pricing_preview(
    session: Session,
    actor: User,
    branch_id: uuid.UUID,
    latitude: float,
    longitude: float,
    subtotal: Decimal,
) -> DeliveryQuoteResponse:
    """Authorised dry-run of the fee calculation (no order is created)."""
    branch = get_branch(session, branch_id)
    _require_store(session, actor, branch.store_id, "delivery.pricing.read")
    result = quote(
        session,
        branch_id=branch_id,
        latitude=latitude,
        longitude=longitude,
        subtotal=subtotal,
    )
    return quote_response(result)


def policy_terms_for_order(
    session: Session, policy: DeliveryPricingPolicy
) -> PolicyTerms:
    return _policy_terms(policy)


def zone_bounds_wkt(zone: DeliveryZone) -> Sequence[Any]:  # pragma: no cover
    del zone
    return ()
