from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class OAuthIdentity(Base):
    """A verified external identity bound to exactly one SOFRA user.

    SOFRA accounts are phone-first: ``users.phone_e164`` stays the only login
    handle and every account still has to verify its phone. This table therefore
    only *links* an external subject to an already provisioned user; it is never
    an alternative account store and it carries no credential of its own.

    ``subject`` is Google's stable ``sub`` claim, never the email address: an
    email can be reassigned by its provider, a subject cannot. The uniqueness
    pair (provider, subject) makes a second link attempt a database error rather
    than an application-layer race, and (user_id, provider) keeps one Google
    account per user so a login can never mean two different identities.
    """

    __tablename__ = "oauth_identities"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('google')", name="ck_oauth_identities_provider"
        ),
        UniqueConstraint(
            "provider", "subject", name="uq_oauth_identities_provider_subject"
        ),
        UniqueConstraint(
            "user_id", "provider", name="uq_oauth_identities_user_provider"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    email_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship()  # noqa: F821 - forward reference
