/** Typed wrappers around every Partner API endpoint used by the dashboard. */

import { apiRequest } from "./partner-api";
import { setTokens } from "./partner-session";
import type {
  Branch,
  BranchCreatePayload,
  BranchItem,
  Brand,
  Category,
  Courier,
  Item,
  Menu,
  MenuCatalog,
  OpeningHour,
  OrderStatus,
  PermissionSet,
  StaffMember,
  StoreDetail,
  StoreOrder,
  StoreSummary,
  TokenResponse,
  User,
  UUID,
} from "./types";

const id = (value: UUID) => encodeURIComponent(value);

const storeBase = (storeId: UUID) => `/partner/stores/${id(storeId)}`;
const branchBase = (storeId: UUID, branchId: UUID) =>
  `${storeBase(storeId)}/branches/${id(branchId)}`;

export interface LoginPayload {
  phone: string;
  password: string;
}

export async function login(payload: LoginPayload): Promise<TokenResponse> {
  const tokens = await apiRequest<TokenResponse>("/auth/login", {
    method: "POST",
    body: payload,
    auth: false,
  });
  setTokens({
    accessToken: tokens.access_token,
    refreshToken: tokens.refresh_token,
    sessionId: tokens.session_id,
  });
  return tokens;
}

export function logout(): Promise<void> {
  return apiRequest<void>("/auth/logout", { method: "POST" }).catch(() => undefined);
}

export function fetchMe(): Promise<User> {
  return apiRequest<User>("/auth/me");
}

export function listStores(): Promise<StoreSummary[]> {
  return apiRequest<StoreSummary[]>("/partner/stores");
}

export function getStore(storeId: UUID): Promise<StoreDetail> {
  return apiRequest<StoreDetail>(storeBase(storeId));
}

export function getPermissions(storeId: UUID): Promise<PermissionSet> {
  return apiRequest<PermissionSet>(`${storeBase(storeId)}/permissions`);
}

export function listBrands(): Promise<Brand[]> {
  return apiRequest<Brand[]>("/partner/brands");
}

export function listStaff(storeId: UUID): Promise<StaffMember[]> {
  return apiRequest<StaffMember[]>(`${storeBase(storeId)}/staff`);
}

export function listBranches(storeId: UUID): Promise<Branch[]> {
  return apiRequest<Branch[]>(`${storeBase(storeId)}/branches`);
}

export function createBranch(
  storeId: UUID,
  payload: BranchCreatePayload,
): Promise<Branch> {
  return apiRequest<Branch>(`${storeBase(storeId)}/branches`, {
    method: "POST",
    body: payload,
  });
}

export function getBranch(storeId: UUID, branchId: UUID): Promise<Branch> {
  return apiRequest<Branch>(branchBase(storeId, branchId));
}

export function updateBranchProfile(
  storeId: UUID,
  branchId: UUID,
  payload: { name?: string; address?: string | null },
): Promise<Branch> {
  return apiRequest<Branch>(`${branchBase(storeId, branchId)}/profile`, {
    method: "PATCH",
    body: payload,
  });
}

export function updateBranchLocation(
  storeId: UUID,
  branchId: UUID,
  payload: { latitude: number; longitude: number },
): Promise<Branch> {
  return apiRequest<Branch>(`${branchBase(storeId, branchId)}/location`, {
    method: "PUT",
    body: payload,
  });
}

export function updateBranchSettings(
  storeId: UUID,
  branchId: UUID,
  payload: { timezone_name: string },
): Promise<Branch> {
  return apiRequest<Branch>(`${branchBase(storeId, branchId)}/settings`, {
    method: "PATCH",
    body: payload,
  });
}

export function listOpeningHours(
  storeId: UUID,
  branchId: UUID,
): Promise<OpeningHour[]> {
  return apiRequest<OpeningHour[]>(`${branchBase(storeId, branchId)}/opening-hours`);
}

export function createOpeningHour(
  storeId: UUID,
  branchId: UUID,
  payload: { day_of_week: number; opens_at: string; closes_at: string },
): Promise<OpeningHour> {
  return apiRequest<OpeningHour>(`${branchBase(storeId, branchId)}/opening-hours`, {
    method: "POST",
    body: payload,
  });
}

export function updateOpeningHour(
  storeId: UUID,
  branchId: UUID,
  hourId: UUID,
  payload: { opens_at?: string; closes_at?: string; is_active?: boolean },
): Promise<OpeningHour> {
  return apiRequest<OpeningHour>(
    `${branchBase(storeId, branchId)}/opening-hours/${id(hourId)}`,
    { method: "PATCH", body: payload },
  );
}

export function listMenus(storeId: UUID, branchId: UUID): Promise<Menu[]> {
  return apiRequest<Menu[]>(`${branchBase(storeId, branchId)}/menus`);
}

export function createMenu(
  storeId: UUID,
  branchId: UUID,
  payload: { name: string; description?: string | null; sort_order?: number },
): Promise<Menu> {
  return apiRequest<Menu>(`${branchBase(storeId, branchId)}/menus`, {
    method: "POST",
    body: payload,
  });
}

export function updateMenu(
  storeId: UUID,
  branchId: UUID,
  menuId: UUID,
  payload: {
    name?: string;
    description?: string | null;
    sort_order?: number;
    is_active?: boolean;
  },
): Promise<Menu> {
  return apiRequest<Menu>(`${branchBase(storeId, branchId)}/menus/${id(menuId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export function getMenuCatalog(
  storeId: UUID,
  branchId: UUID,
  menuId: UUID,
): Promise<MenuCatalog> {
  return apiRequest<MenuCatalog>(
    `${branchBase(storeId, branchId)}/menus/${id(menuId)}/catalog`,
  );
}

export function createCategory(
  storeId: UUID,
  branchId: UUID,
  menuId: UUID,
  payload: { name: string; description?: string | null; sort_order?: number },
): Promise<Category> {
  return apiRequest<Category>(
    `${branchBase(storeId, branchId)}/menus/${id(menuId)}/categories`,
    { method: "POST", body: payload },
  );
}

export function updateCategory(
  storeId: UUID,
  branchId: UUID,
  categoryId: UUID,
  payload: {
    name?: string;
    description?: string | null;
    sort_order?: number;
    is_active?: boolean;
  },
): Promise<Category> {
  return apiRequest<Category>(
    `${branchBase(storeId, branchId)}/categories/${id(categoryId)}`,
    { method: "PATCH", body: payload },
  );
}

export function createItem(
  storeId: UUID,
  branchId: UUID,
  categoryId: UUID,
  payload: {
    name: string;
    description?: string | null;
    image_url?: string | null;
    sort_order?: number;
  },
): Promise<Item> {
  return apiRequest<Item>(
    `${branchBase(storeId, branchId)}/categories/${id(categoryId)}/items`,
    { method: "POST", body: payload },
  );
}

export function updateItem(
  storeId: UUID,
  branchId: UUID,
  itemId: UUID,
  payload: {
    name?: string;
    description?: string | null;
    image_url?: string | null;
    sort_order?: number;
    is_active?: boolean;
  },
): Promise<Item> {
  return apiRequest<Item>(`${branchBase(storeId, branchId)}/items/${id(itemId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export function setItemPrice(
  storeId: UUID,
  branchId: UUID,
  itemId: UUID,
  payload: { price: string; currency: string; is_available: boolean },
): Promise<BranchItem> {
  return apiRequest<BranchItem>(
    `${branchBase(storeId, branchId)}/items/${id(itemId)}/price`,
    { method: "PUT", body: payload },
  );
}

export function listStoreOrders(
  storeId: UUID,
  offset = 0,
  limit = 50,
): Promise<StoreOrder[]> {
  return apiRequest<StoreOrder[]>(
    `/stores/${id(storeId)}/orders?offset=${offset}&limit=${limit}`,
  );
}

export function updateOrderStatus(
  orderId: UUID,
  status: OrderStatus,
  reason?: string | null,
): Promise<StoreOrder> {
  return apiRequest<StoreOrder>(`/orders/${id(orderId)}/status`, {
    method: "PATCH",
    body: { status, reason: reason ?? null },
  });
}

export function decideCancellation(
  orderId: UUID,
  decision: "approved" | "rejected",
  reason?: string | null,
): Promise<StoreOrder> {
  return apiRequest<StoreOrder>(
    `/orders/${id(orderId)}/cancellation-decision`,
    { method: "POST", body: { decision, reason: reason ?? null } },
  );
}

export function listCouriers(storeId: UUID): Promise<Courier[]> {
  return apiRequest<Courier[]>(`/stores/${id(storeId)}/couriers`);
}

export function assignCourier(
  orderId: UUID,
  courierId: UUID,
): Promise<unknown> {
  return apiRequest(`/orders/${id(orderId)}/delivery/assign`, {
    method: "POST",
    body: { courier_id: courierId },
  });
}

/**
 * Publish a ready order to the courier pool.
 *
 * This is what makes the order visible to drivers as an offer; the backend is
 * idempotent, so pressing it twice never creates a second delivery.
 */
export function requestCourier(
  orderId: UUID,
  reason: string | null = null,
): Promise<unknown> {
  return apiRequest(`/orders/${id(orderId)}/delivery/request`, {
    method: "POST",
    body: { reason },
  });
}

export interface OrderTracking {
  order_id: UUID;
  order_status: string;
  delivery_status: string | null;
  courier: { display_name: string; phone_e164: string | null } | null;
  location: {
    latitude: string;
    longitude: string;
    recorded_at: string;
    accuracy_m: string | null;
  } | null;
  location_is_stale: boolean;
  updated_at: string | null;
}

/** Courier assignment, position and delivery status for one order. */
export function getOrderTracking(orderId: UUID): Promise<OrderTracking> {
  return apiRequest(`/orders/${id(orderId)}/tracking`);
}
