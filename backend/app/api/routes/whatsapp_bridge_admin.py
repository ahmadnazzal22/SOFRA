"""Admin-only control plane for the isolated WhatsApp bridge.

The bridge URL and local token are server configuration, never browser input.
All state-changing operations are recorded without QR/session material.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user
from app.db.session import get_db
from app.models.identity import User
from app.services.audit import record_event

router = APIRouter(prefix="/admin/whatsapp-bridge", tags=["whatsapp-bridge-admin"])


def _bridge_call(method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    base_url = os.getenv("SOFRA_WHATSAPP_BRIDGE_URL", "").strip().rstrip("/")
    token = (os.getenv("SOFRA_WHATSAPP_BRIDGE_TOKEN") or os.getenv("BRIDGE_LOCAL_TOKEN") or "").strip()
    if not base_url or len(token.encode("utf-8")) < 32:
        raise HTTPException(status_code=503, detail="WhatsApp bridge is not configured.")
    try:
        response = httpx.request(
            method,
            f"{base_url}{path}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json=payload if payload is not None else None,
            timeout=6.0,
        )
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="WhatsApp bridge is unavailable.") from None
    if response.status_code >= 400:
        safe_status = response.status_code if response.status_code in {400, 401, 404, 409, 503} else 502
        raise HTTPException(status_code=safe_status, detail="WhatsApp bridge request failed.")
    try:
        return response.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="WhatsApp bridge returned an invalid response.") from None


@router.get("/status")
def whatsapp_bridge_status(_: User = Depends(get_admin_user)) -> Any:
    return _bridge_call("GET", "/v1/status")


@router.get("/qr")
def whatsapp_bridge_qr(_: User = Depends(get_admin_user)) -> Any:
    return _bridge_call("GET", "/v1/qr")


@router.post("/connect")
def whatsapp_bridge_connect(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> Any:
    result = _bridge_call("POST", "/v1/connect")
    record_event(session, "admin.whatsapp_bridge.connect", actor_user_id=admin.id, details={"status": result.get("status", "unknown")})
    session.commit()
    return result


@router.post("/disconnect")
def whatsapp_bridge_disconnect(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> Any:
    result = _bridge_call("POST", "/v1/disconnect")
    record_event(session, "admin.whatsapp_bridge.disconnect", actor_user_id=admin.id, details={"status": result.get("status", "unknown")})
    session.commit()
    return result


@router.post("/logout")
def whatsapp_bridge_logout(
    body: dict[str, Any] = Body(...),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> Any:
    if body.get("confirm") is not True:
        raise HTTPException(status_code=400, detail="Explicit confirmation is required.")
    result = _bridge_call("POST", "/v1/logout", {"confirm": True})
    record_event(session, "admin.whatsapp_bridge.logout", actor_user_id=admin.id, details={"status": result.get("status", "unknown")})
    session.commit()
    return result


@router.post("/settings")
def whatsapp_bridge_settings(
    body: dict[str, Any] = Body(...),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> Any:
    if set(body) - {"receiveEnabled", "sendEnabled"}:
        raise HTTPException(status_code=422, detail="Unsupported WhatsApp setting.")
    if "receiveEnabled" in body and not isinstance(body["receiveEnabled"], bool):
        raise HTTPException(status_code=422, detail="Invalid receiving setting.")
    if body.get("sendEnabled") not in (None, False):
        raise HTTPException(status_code=403, detail="Outbound sending is disabled.")
    result = _bridge_call("POST", "/v1/settings", body)
    record_event(
        session,
        "admin.whatsapp_bridge.settings",
        actor_user_id=admin.id,
        details={"receive_enabled": result.get("receiveEnabled", False), "send_enabled": False},
    )
    session.commit()
    return result
