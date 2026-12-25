"""ORM models registered for Alembic metadata discovery."""

from app.models.assistant import (
    AssistantConversation,
    AssistantMessage,
    AssistantOrderConfirmation,
)
from app.models.authentication import (
    AccountInvitation,
    AuthAuditLog,
    PhoneVerificationCode,
    PhoneVerificationLimit,
    RefreshSession,
    RefreshTokenHistory,
)
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    Brand,
    CatalogImportRun,
    Category,
    Item,
    Menu,
)
from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceImportBatch,
    SourceMenu,
    SourceRestaurant,
)
from app.models.claims import RestaurantClaim
from app.models.identity import Permission, Role, User
from app.models.ordering import (
    Courier,
    CourierLocation,
    Delivery,
    DeliveryEvent,
    OrderPayment,
)
from app.models.orders import Order, OrderEvent, OrderItem
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission

__all__ = [
    "AccountInvitation",
    "AssistantConversation",
    "AssistantMessage",
    "AssistantOrderConfirmation",
    "AuthAuditLog",
    "Branch",
    "BranchItem",
    "BranchOpeningHour",
    "Brand",
    "CatalogImportRun",
    "Category",
    "Courier",
    "CourierLocation",
    "Delivery",
    "DeliveryEvent",
    "OrderPayment",
    "Item",
    "Menu",
    "Order",
    "OrderEvent",
    "OrderItem",
    "Permission",
    "PhoneVerificationCode",
    "PhoneVerificationLimit",
    "RefreshSession",
    "RefreshTokenHistory",
    "RestaurantClaim",
    "Role",
    "SourceCatalogItem",
    "SourceImportBatch",
    "SourceMenu",
    "SourceRestaurant",
    "Store",
    "StoreMembership",
    "StoreRole",
    "StoreRolePermission",
    "User",
]
