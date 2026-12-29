"""Signed inbound webhook receiver for the isolated WhatsApp bridge.

Only event metadata and a body digest are persisted. Message text is accepted
in the request body for future application processing but is not stored or
written to logs/audit records by this receiver.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(prefix="/integrations/whatsapp", tags=["whatsapp-bridge"])
_EVENT_ID = re.compile(r"^wa:[a-f0-9]{64}$")
_SENDER_REF = re.compile(r"^[a-f0-9]{64}$")
_ALLOWED_TYPES = {"text", "image", "audio", "video", "document", "other"}


def _verify_signature(raw: bytes, timestamp: str, signature: str, secret: str) -> bool:
    expected = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    supplied = signature.removeprefix("sha256=").strip()
    return len(supplied) == 64 and hmac.compare_digest(expected, supplied)


@router.post("/webhook")
async def receive_whatsapp_webhook(
    request: Request,
    session: Session = Depends(get_db),
) -> dict[str, object]:
    secret = os.getenv("SOFRA_WHATSAPP_WEBHOOK_HMAC_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        raise HTTPException(status_code=503, detail="Webhook receiver is not configured.")

    raw = await request.body()
    if len(raw) > 64 * 1024:
        raise HTTPException(status_code=413, detail="Webhook body is too large.")

    timestamp = request.headers.get("x-sofra-timestamp", "")
    signature = request.headers.get("x-sofra-signature", "")
    event_header = request.headers.get("x-sofra-event-id", "")
    try:
        if not timestamp.isascii() or not timestamp.isdigit():
            raise ValueError("invalid timestamp")
        sent_at = int(timestamp)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.") from None

    if abs(int(time.time()) - sent_at) > 300 or not _verify_signature(raw, timestamp, signature, secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid webhook payload.") from None

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook payload.")
    event_id = payload.get("event_id")
    sender_ref = payload.get("sender_ref")
    message_type = payload.get("message_type")
    message_text = payload.get("text")
    if (
        not isinstance(event_id, str)
        or not _EVENT_ID.fullmatch(event_id)
        or event_id != event_header
        or not isinstance(sender_ref, str)
        or not _SENDER_REF.fullmatch(sender_ref)
        or not isinstance(message_type, str)
        or message_type not in _ALLOWED_TYPES
        or payload.get("schema_version") != 1
        or type(payload.get("timestamp")) is not int
        or not isinstance(payload.get("is_group"), bool)
        or (message_text is not None and (not isinstance(message_text, str) or len(message_text) > 16000))
    ):
        raise HTTPException(status_code=422, detail="Invalid webhook event.")

    digest = hashlib.sha256(raw).hexdigest()
    result = session.execute(
        text(
            """
            INSERT INTO sofra_whatsapp_inbound_events
                (event_id, sender_ref, message_type, body_sha256, received_at)
            VALUES
                (:event_id, :sender_ref, :message_type, :body_sha256, :received_at)
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """
        ),
        {
            "event_id": event_id,
            "sender_ref": sender_ref,
            "message_type": message_type,
            "body_sha256": digest,
            "received_at": datetime.now(timezone.utc),
        },
    )
    inserted = result.scalar_one_or_none() is not None
    session.commit()
    # Do not return message content or sender identifiers.
    return {"accepted": True, "duplicate": not inserted, "event_id": event_id}
