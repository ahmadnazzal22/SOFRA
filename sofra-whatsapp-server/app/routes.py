from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.meta_client import verify_webhook_signature
from app.security import RateLimiter, client_key, require_internal_token
from app.services.message_service import (
    enqueue_message,
    message_summary,
    render_template_body,
)
from app.storage import (
    apply_inbound_message,
    apply_status_update,
    get_message,
    list_messages,
    list_templates,
    process_webhook_event,
    stats,
    upsert_template,
    waha_message_identity,
)
from app.waha_client import verify_waha_webhook_signature

logger = logging.getLogger(__name__)


def _map_waha_ack(ack: Any) -> str | None:
    """Map a WAHA ack level to a message status.

    WAHA: -1 error, 0 pending, 1 server, 2 device, 3 read, 4 played.
    """
    try:
        value = int(ack)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return "failed"
    if value >= 3:
        return "read"
    if value == 2:
        return "delivered"
    return "sent"


class TextMessageRequest(BaseModel):
    recipient: str
    body: str = Field(min_length=1, max_length=4096)
    idempotency_key: str | None = None
    correlation_id: str | None = None


class TemplateMessageRequest(BaseModel):
    recipient: str
    template_name: str
    language: str = "ar"
    variables: dict[str, Any] = Field(default_factory=dict)
    components: list[dict[str, Any]] | None = None
    idempotency_key: str | None = None
    correlation_id: str | None = None


class TemplateUpsertRequest(BaseModel):
    name: str
    language: str = "ar"
    category: str = "utility"
    body: str
    variables: list[str] = Field(default_factory=list)
    status: str = "draft"
    meta_template_id: str | None = None


def build_router(settings: Settings, rate_limiter: RateLimiter) -> APIRouter:
    router = APIRouter()

    def auth(authorization: str | None = Header(default=None, alias="Authorization")):
        require_internal_token(settings, authorization)

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "sofra-whatsapp-server"}

    @router.get("/ready")
    async def ready() -> dict[str, Any]:
        try:
            from app.storage import _connect

            conn = _connect(settings.db_path)
            conn.execute("SELECT 1")
            conn.close()
            return {
                "status": "ready",
                "database": "ok",
                "meta_configured": settings.meta_configured,
                "waha_configured": settings.waha_configured,
                "provider": settings.provider_name,
                "mock_meta": settings.mock_meta,
                "real_send_enabled": settings.real_send_enabled,
            }
        except Exception as exc:  # noqa: BLE001
            logger.warning("readiness failed: %s", exc)
            raise HTTPException(status_code=503, detail="not_ready")

    @router.get("/metrics")
    async def metrics(authorization: str | None = Header(default=None, alias="Authorization")):
        auth(authorization)
        return stats(settings.db_path)

    @router.post("/v1/messages/text", status_code=202)
    async def send_text(
        body: TextMessageRequest,
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        rate_limiter.check(client_key(request))
        try:
            message = enqueue_message(
                settings,
                recipient=body.recipient,
                kind="text",
                payload={"body": body.body},
                idempotency_key=body.idempotency_key,
                correlation_id=body.correlation_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"message": message_summary(message)}

    @router.post("/v1/messages/template", status_code=202)
    async def send_template(
        body: TemplateMessageRequest,
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        rate_limiter.check(client_key(request))
        try:
            message = enqueue_message(
                settings,
                recipient=body.recipient,
                kind="template",
                payload={
                    "template_name": body.template_name,
                    "language": body.language,
                    "variables": body.variables,
                    "components": body.components,
                },
                template_name=body.template_name,
                idempotency_key=body.idempotency_key,
                correlation_id=body.correlation_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"message": message_summary(message)}

    @router.get("/v1/messages/{message_id}")
    async def get_message_status(
        message_id: str,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        message = get_message(settings.db_path, message_id)
        if message is None:
            raise HTTPException(status_code=404, detail="Message not found.")
        return {"message": message_summary(message)}

    @router.get("/v1/messages")
    async def list_recent_messages(
        limit: int = 50,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        limit = max(1, min(limit, 200))
        return {"messages": [message_summary(m) for m in list_messages(settings.db_path, limit)]}

    @router.post("/v1/templates", status_code=201)
    async def upsert_template_endpoint(
        body: TemplateUpsertRequest,
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        upsert_template(
            settings.db_path,
            {
                "name": body.name,
                "language": body.language,
                "category": body.category,
                "body": body.body,
                "variables": body.variables,
                "status": body.status,
                "meta_template_id": body.meta_template_id,
            },
        )
        return {"status": "ok"}

    @router.get("/v1/templates")
    async def list_templates_endpoint(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        return {"templates": list_templates(settings.db_path)}

    @router.post("/v1/templates/render")
    async def render_template_endpoint(
        body: dict[str, Any],
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> dict[str, Any]:
        auth(authorization)
        template_body = str(body.get("body", ""))
        variables = body.get("variables", {}) or {}
        return {"rendered": render_template_body(template_body, variables)}

    # Webhook verification (Meta)
    @router.get("/webhooks/whatsapp")
    async def webhook_verify(
        request: Request,
    ) -> Any:
        params = request.query_params
        mode = params.get("hub.mode")
        token = params.get("hub.verify_token")
        challenge = params.get("hub.challenge")
        if mode == "subscribe" and token and settings.meta_webhook_verify_token and hmac.compare_digest(token, settings.meta_webhook_verify_token):
            from fastapi.responses import PlainTextResponse

            return PlainTextResponse(challenge or "")
        raise HTTPException(status_code=403, detail="Verification failed.")

    @router.post("/webhooks/whatsapp")
    async def webhook_receive(request: Request) -> dict[str, str]:
        raw = await request.body()
        waha_signature = request.headers.get("X-Webhook-Hmac")
        meta_signature = request.headers.get("X-Hub-Signature-256")
        strict = settings.env.lower() in {"production", "prod"} or os.getenv("SOFRA_WHATSAPP_SECURITY_STRICT", "").lower() in {"1", "true", "yes", "on"}
        # Only the active provider's secret is authoritative. Configuring both secrets
        # must not widen acceptance: a Meta-signed body is rejected while provider=waha.
        if settings.provider_name == "waha":
            # WAHA is bound to a real session, so an unsigned webhook is never
            # acceptable, including in development. Meta keeps its prior behavior.
            if not settings.waha_webhook_hmac_key:
                raise HTTPException(status_code=503, detail="Webhook signature verification is not configured.")
            if waha_signature is None or not verify_waha_webhook_signature(
                settings.waha_webhook_hmac_key, raw, waha_signature
            ):
                raise HTTPException(status_code=403, detail="Invalid signature.")
        else:
            if settings.meta_app_secret:
                if meta_signature is None or not verify_webhook_signature(
                    settings.meta_app_secret, raw, meta_signature
                ):
                    raise HTTPException(status_code=403, detail="Invalid signature.")
            elif strict:
                raise HTTPException(status_code=503, detail="Webhook signature verification is not configured.")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON.")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Invalid payload.")

        def process_once(event_id: str, event_type: str, event_payload: Any, apply: Any = None) -> str:
            """Dedup + mutation + processed mark in one transaction (crash consistent).

            "duplicate" means an earlier committed attempt already applied it; a crash
            anywhere leaves no partial state, so a provider retry is always safe.
            """
            return process_webhook_event(
                settings.db_path, event_id, event_type, event_payload, apply=apply
            )

        # WAHA webhook envelope.
        if "event" in payload and "payload" in payload:
            event_name = str(payload.get("event") or "")
            session = payload.get("session")
            waha_payload = payload.get("payload") or {}
            if not isinstance(waha_payload, dict):
                waha_payload = {}
            if event_name in {"message", "message.any"}:
                msg = waha_payload
                # One canonical identity drives both the dedup key and the stored row.
                # For messages with an id this preserves the legacy event_id exactly.
                provider_id = waha_message_identity(msg)
                is_outbound = msg.get("fromMe") is True or str(
                    msg.get("source") or ""
                ).strip().lower() == "api"

                def apply_inbound(conn: Any) -> None:
                    apply_inbound_message(
                        conn,
                        provider_id=provider_id,
                        message=msg,
                        session=session,
                        event_name=event_name,
                    )

                # WAHA's message.any also fires for our own sends. Still record the
                # event for audit, but never treat those messages as customer inbound.
                process_once(
                    f"waha-message:{provider_id}",
                    f"waha:{event_name}",
                    {
                        "session": session,
                        "message": msg,
                        "has_media": bool(msg.get("hasMedia")),
                        "media": msg.get("media"),
                    },
                    apply=None if is_outbound else apply_inbound,
                )
            elif event_name == "message.ack":
                ack = waha_payload.get("ack")
                provider_id = waha_payload.get("id")
                mapped = _map_waha_ack(ack)
                # Ack levels are distinct events: a replayed identical ack is deduped,
                # while a genuine later level is still processed.
                event_id = f"waha-ack:{provider_id}:{ack}"

                def apply_ack(conn: Any) -> None:
                    if provider_id and mapped:
                        apply_status_update(conn, str(provider_id), mapped)

                process_once(
                    event_id,
                    "waha:message.ack",
                    {"session": session, "ack": waha_payload},
                    apply=apply_ack if mapped else None,
                )
            else:
                event_id = str(payload.get("id") or hashlib.sha256(raw).hexdigest())
                process_once(f"waha-event:{event_name or 'event'}:{event_id}", f"waha:{event_name or 'event'}", payload)
        else:
            # Meta webhook envelope.
            entries = payload.get("entry", []) if isinstance(payload, dict) else []
            for entry in entries:
                for change in entry.get("changes", []):
                    value = change.get("value", {}) or {}
                    for st in value.get("statuses", []) or []:
                        meta_id = st.get("id")
                        status_value = st.get("status")
                        if meta_id and status_value:
                            mapped = {
                                "sent": "sent",
                                "delivered": "delivered",
                                "read": "read",
                                "failed": "failed",
                            }.get(status_value, status_value)

                            def apply_meta(conn: Any, mid: str = str(meta_id), st: str = mapped) -> None:
                                apply_status_update(conn, mid, st)

                            # Meta status callbacks were previously applied without any
                            # dedup record; they now share the atomic dedup path.
                            process_once(
                                f"meta-status:{meta_id}:{status_value}",
                                "meta:status",
                                {"id": meta_id, "status": status_value},
                                apply=apply_meta,
                            )
                    for msg in value.get("messages", []) or []:
                        msg_id = msg.get("id") or hashlib.sha256(raw).hexdigest()
                        process_once(
                            str(msg_id),
                            "incoming_message",
                            {"message": msg, "value": value},
                        )

        # Store whole payload for audit (idempotent by hash); never fatal to delivery.
        try:
            audit_id = f"webhook-payload:{hashlib.sha256(raw).hexdigest()}"
            process_once(audit_id, "webhook_payload", payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("webhook audit store failed: %s", exc)
        return {"status": "received"}

    return router