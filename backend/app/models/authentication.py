from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BIGINT,
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.identity import Role, User
    from app.models.stores import Store

_JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


class AccountInvitation(Base):
    __tablename__ = "account_invitations"
    __table_args__ = (
        CheckConstraint(
            "phone_e164 ~ '^[+][1-9][0-9]{7,14}$'",
            name="ck_account_invitations_phone_e164",
        ),
        CheckConstraint(
            "(store_id IS NULL) = (store_role_id IS NULL)",
            name="ck_account_invitations_target_role_pair",
        ),
        CheckConstraint(
            "(store_id IS NULL) = (global_role_id IS NOT NULL)",
            name="ck_account_invitations_target_role_kind",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_account_invitations_expires_after_creation",
        ),
        CheckConstraint(
            "expires_at <= created_at + INTERVAL '72 hours'",
            name="ck_account_invitations_max_lifetime",
        ),
        CheckConstraint(
            "accepted_at IS NULL OR cancelled_at IS NULL",
            name="ck_account_invitations_single_terminal_state",
        ),
        CheckConstraint(
            "length(token_hash) = 64", name="ck_account_invitations_token_hash_length"
        ),
        ForeignKeyConstraint(
            ["store_id", "store_role_id"],
            ["store_roles.store_id", "store_roles.id"],
            name="fk_account_invitations_store_role_scope",
            ondelete="RESTRICT",
        ),
        Index("ix_account_invitations_phone_created", "phone_e164", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    phone_e164: Mapped[str] = mapped_column(String(16), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    global_role_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT")
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE")
    )
    store_role_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("(CURRENT_TIMESTAMP + INTERVAL '72 hours')"),
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    invited_by: Mapped[User] = relationship(foreign_keys=[invited_by_user_id])
    accepted_by: Mapped[User | None] = relationship(foreign_keys=[accepted_by_user_id])
    global_role: Mapped[Role | None] = relationship()
    store: Mapped[Store | None] = relationship()


class PhoneVerificationCode(Base):
    __tablename__ = "phone_verification_codes"
    __table_args__ = (
        CheckConstraint(
            "phone_e164 ~ '^[+][1-9][0-9]{7,14}$'",
            name="ck_phone_verification_codes_phone_e164",
        ),
        CheckConstraint(
            "purpose IN ('registration', 'password_reset', 'phone_change', "
            "'invitation_acceptance')",
            name="ck_phone_verification_codes_purpose",
        ),
        CheckConstraint(
            "channel IN ('whatsapp', 'sms')", name="ck_phone_verification_codes_channel"
        ),
        CheckConstraint(
            "length(code_hmac) = 64", name="ck_phone_verification_codes_hmac_length"
        ),
        CheckConstraint(
            "attempt_count >= 0", name="ck_phone_verification_codes_attempt_count"
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_phone_verification_codes_expires_after_creation",
        ),
        CheckConstraint(
            "expires_at <= created_at + INTERVAL '2 minutes'",
            name="ck_phone_verification_codes_max_lifetime",
        ),
        Index(
            "ix_phone_verification_codes_phone_purpose_created",
            "phone_e164",
            "purpose",
            "created_at",
        ),
        Index(
            "uq_phone_verification_codes_unconsumed",
            "phone_e164",
            "purpose",
            unique=True,
            postgresql_where=text("consumed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    phone_e164: Mapped[str] = mapped_column(String(16), nullable=False)
    purpose: Mapped[str] = mapped_column(String(24), nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    code_hmac: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("(CURRENT_TIMESTAMP + INTERVAL '2 minutes')"),
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User | None] = relationship()


class PhoneVerificationLimit(Base):
    __tablename__ = "phone_verification_limits"
    __table_args__ = (
        CheckConstraint(
            "phone_e164 ~ '^[+][1-9][0-9]{7,14}$'",
            name="ck_phone_verification_limits_phone_e164",
        ),
        CheckConstraint(
            "purpose IN ('registration', 'password_reset', 'phone_change', "
            "'invitation_acceptance')",
            name="ck_phone_verification_limits_purpose",
        ),
        CheckConstraint(
            "sends_in_window BETWEEN 0 AND 3",
            name="ck_phone_verification_limits_send_count",
        ),
        CheckConstraint(
            "failed_attempts >= 0", name="ck_phone_verification_limits_failed_attempts"
        ),
    )

    phone_e164: Mapped[str] = mapped_column(String(16), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(24), primary_key=True)
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sends_in_window: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    next_send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class RefreshSession(Base):
    __tablename__ = "refresh_sessions"
    __table_args__ = (
        Index(
            "uq_refresh_sessions_active_user",
            "user_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(64))

    user: Mapped[User] = relationship(back_populates="refresh_sessions")
    token_history: Mapped[list[RefreshTokenHistory]] = relationship(
        back_populates="session", cascade="all, delete-orphan", passive_deletes=True
    )


class RefreshTokenHistory(Base):
    __tablename__ = "refresh_token_history"
    __table_args__ = (
        UniqueConstraint(
            "refresh_session_id",
            "token_hash",
            name="uq_refresh_token_history_session_hash",
        ),
        UniqueConstraint(
            "refresh_session_id",
            "replaced_by_token_hash",
            name="uq_refresh_token_history_successor",
        ),
        CheckConstraint(
            "length(token_hash) = 64", name="ck_refresh_token_history_hash_length"
        ),
        CheckConstraint(
            "(consumed_at IS NULL) = (replaced_by_token_hash IS NULL)",
            name="ck_refresh_token_history_rotation_pair",
        ),
        CheckConstraint(
            "consumed_at IS NULL OR consumed_at >= issued_at",
            name="ck_refresh_token_history_consumed_after_issue",
        ),
        ForeignKeyConstraint(
            ["refresh_session_id", "replaced_by_token_hash"],
            [
                "refresh_token_history.refresh_session_id",
                "refresh_token_history.token_hash",
            ],
            name="fk_refresh_token_history_successor_same_session",
            ondelete="RESTRICT",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index(
            "uq_refresh_token_history_current_per_session",
            "refresh_session_id",
            unique=True,
            postgresql_where=text("consumed_at IS NULL"),
        ),
        Index(
            "ix_refresh_token_history_session_issued", "refresh_session_id", "issued_at"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    refresh_session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("refresh_sessions.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by_token_hash: Mapped[str | None] = mapped_column(String(64))

    session: Mapped[RefreshSession] = relationship(back_populates="token_history")


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_logs"
    __table_args__ = (
        Index("ix_auth_audit_logs_actor_created", "actor_user_id", "created_at"),
        Index("ix_auth_audit_logs_subject_created", "subject_user_id", "created_at"),
        Index("ix_auth_audit_logs_event_created", "event_type", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    subject_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    details: Mapped[dict[str, object]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), default=dict, nullable=False
    )

    actor: Mapped[User | None] = relationship(foreign_keys=[actor_user_id])
    subject: Mapped[User | None] = relationship(foreign_keys=[subject_user_id])


class AdminMfaCredential(Base):
    __tablename__ = "admin_mfa_credentials"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    encrypted_secret: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    enabled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_used_counter: Mapped[int | None] = mapped_column(BIGINT)
    failed_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    user: Mapped[User] = relationship()


class AdminMfaEnrollmentRequest(Base):
    __tablename__ = "admin_mfa_enrollment_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    requested_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    encrypted_secret: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    last_used_counter: Mapped[int | None] = mapped_column(BIGINT)
    replaces_existing: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    requested_by: Mapped[User] = relationship(foreign_keys=[requested_by_user_id])
    approved_by: Mapped[User | None] = relationship(foreign_keys=[approved_by_user_id])
    rejected_by: Mapped[User | None] = relationship(foreign_keys=[rejected_by_user_id])


class AdminMfaLoginChallenge(Base):
    __tablename__ = "admin_mfa_login_challenges"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    purpose: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    enrollment_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("admin_mfa_enrollment_requests.id", ondelete="CASCADE"),
        nullable=True,
    )

    user: Mapped[User] = relationship()
    enrollment_request: Mapped[AdminMfaEnrollmentRequest | None] = relationship()
