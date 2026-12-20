from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.catalog import Branch
    from app.models.identity import Permission, User


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (
        UniqueConstraint("test_data_key", name="uq_stores_test_data_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    roles: Mapped[list[StoreRole]] = relationship(back_populates="store")
    memberships: Mapped[list[StoreMembership]] = relationship(back_populates="store")
    branches: Mapped[list[Branch]] = relationship(back_populates="store")


class StoreRole(Base):
    __tablename__ = "store_roles"
    __table_args__ = (
        UniqueConstraint("store_id", "key", name="uq_store_roles_store_key"),
        UniqueConstraint("store_id", "id", name="uq_store_roles_store_id"),
        CheckConstraint(
            "key IN ('owner', 'manager', 'order_staff', 'menu_staff')",
            name="ck_store_roles_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )

    store: Mapped[Store] = relationship(back_populates="roles")
    permission_links: Mapped[list[StoreRolePermission]] = relationship(
        back_populates="store_role", cascade="all, delete-orphan"
    )
    memberships: Mapped[list[StoreMembership]] = relationship(
        back_populates="store_role",
        primaryjoin="StoreRole.id == StoreMembership.store_role_id",
        foreign_keys="StoreMembership.store_role_id",
    )


class StoreRolePermission(Base):
    __tablename__ = "store_role_permissions"

    store_role_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("store_roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("permissions.id", ondelete="CASCADE"), primary_key=True
    )

    store_role: Mapped[StoreRole] = relationship(back_populates="permission_links")
    permission: Mapped[Permission] = relationship(back_populates="store_role_links")


class StoreMembership(Base):
    __tablename__ = "store_memberships"
    __table_args__ = (
        UniqueConstraint("store_id", "user_id", name="uq_store_memberships_store_user"),
        ForeignKeyConstraint(
            ["store_id", "store_role_id"],
            ["store_roles.store_id", "store_roles.id"],
            name="fk_store_memberships_store_role_scope",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'revoked')",
            name="ck_store_memberships_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    store_role_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    store: Mapped[Store] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(back_populates="store_memberships")
    store_role: Mapped[StoreRole] = relationship(
        back_populates="memberships",
        primaryjoin="StoreRole.id == StoreMembership.store_role_id",
        foreign_keys="StoreMembership.store_role_id",
    )
