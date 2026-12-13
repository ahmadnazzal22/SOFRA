from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.authentication import RefreshSession
    from app.models.stores import StoreMembership, StoreRolePermission


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (
        CheckConstraint(
            "key IN ('customer', 'courier', 'admin', 'staff')", name="ck_roles_key"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    users: Mapped[list[User]] = relationship(back_populates="global_role")


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    store_role_links: Mapped[list[StoreRolePermission]] = relationship(
        back_populates="permission"
    )


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "phone_e164 IS NULL OR phone_e164 ~ '^[+][1-9][0-9]{7,14}$'",
            name="ck_users_phone_e164",
        ),
        CheckConstraint(
            "status IN ('pending', 'active', 'suspended', 'disabled')",
            name="ck_users_status",
        ),
        CheckConstraint(
            "length(password_hash) > 0", name="ck_users_password_hash_not_empty"
        ),
        CheckConstraint(
            "email IS NULL OR email = lower(email)", name="ck_users_email_lowercase"
        ),
        CheckConstraint(
            "phone_e164 IS NOT NULL OR email IS NOT NULL",
            name="ck_users_has_identity",
        ),
        Index("uq_users_email", "email", unique=True),
                Index(
            "uq_users_username_lower",
            text("lower(username)"),
            unique=True,
            postgresql_where=text("username IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    phone_e164: Mapped[str | None] = mapped_column(
        String(16), unique=True, nullable=True
    )
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    role_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("roles.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    phone_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email: Mapped[str | None] = mapped_column(String(320))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    profile_completed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    global_role: Mapped[Role | None] = relationship(back_populates="users")
    store_memberships: Mapped[list[StoreMembership]] = relationship(
        back_populates="user"
    )
    refresh_sessions: Mapped[list[RefreshSession]] = relationship(back_populates="user")


class GoogleIdentity(Base):
    __tablename__ = "google_identities"
    __table_args__ = (
        CheckConstraint("length(subject) > 0", name="ck_google_identities_subject"),
        CheckConstraint(
            "email IS NOT NULL AND email = lower(email)",
            name="ck_google_identities_email_lowercase",
        ),
        UniqueConstraint("subject", name="uq_google_identities_subject"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, index=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_authenticated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AdminPermissionGrant(Base):
    """Explicit per-admin grant for approved admin-level permission keys.

    Grants are never implied by a role or by the permission catalogue. The
    phone-reveal key is seeded with no rows, so every reveal stays hidden until
    SOFRA Admin explicitly grants it to a named administrator.
    """

    __tablename__ = "admin_permission_grants"
    __table_args__ = (
        CheckConstraint(
            "length(btrim(grant_reason)) > 0",
            name="ck_admin_permission_grants_reason",
        ),
        UniqueConstraint("user_id", "permission_id", name="uq_admin_permission_grants"),
        Index("ix_admin_permission_grants_permission", "permission_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"), nullable=False
    )
    granted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    grant_reason: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])
    permission: Mapped[Permission] = relationship()

