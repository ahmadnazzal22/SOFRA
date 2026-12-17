/** Types mirroring the SOFRA Partner API (and the auth endpoints it reuses). */

export type UUID = string;

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  refresh_token: string;
  session_id: UUID;
}

export interface User {
  id: UUID;
  phone_e164: string;
  status: string;
  phone_verified_at: string | null;
  global_role: string | null;
}

export interface StoreSummary {
  id: UUID;
  name: string;
  is_active: boolean;
  role_key: string | null;
  role_name: string | null;
  branch_count: number;
  permissions: string[];
}

export interface BranchSummary {
  id: UUID;
  name: string;
  city: string | null;
  district: string | null;
  review_status: string;
  address: string | null;
}

export interface StoreDetail extends StoreSummary {
  created_at: string;
  branches: BranchSummary[];
}

export interface PermissionSet {
  store_id: UUID;
  role_key: string | null;
  role_name: string | null;
  permissions: string[];
}

export interface StaffMember {
  membership_id: UUID;
  user_id: UUID;
  phone_e164: string;
  status: string;
  role_key: string;
  role_name: string;
  created_at: string;
}

export interface Brand {
  id: UUID;
  name: string;
  description: string | null;
  logo_url: string | null;
  review_status: string;
  is_active: boolean;
}

export interface Branch {
  id: UUID;
  store_id: UUID;
  brand_id: UUID;
  name: string;
  address: string | null;
  timezone_name: string;
  latitude: number | null;
  longitude: number | null;
  review_status: string;
  city: string | null;
  district: string | null;
  contact_label: string | null;
  is_test_data: boolean;
  test_data_retired: boolean;
  data_verification_status: string;
  location_source: string | null;
  test_service_status: string;
  delivery_radius_m: number | null;
  delivery_fee: string | null;
  delivery_policy_source: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpeningHour {
  id: UUID;
  branch_id: UUID;
  day_of_week: number;
  opens_at: string;
  closes_at: string;
  is_active: boolean;
  source: string;
  verification_status: string;
}

export interface Menu {
  id: UUID;
  branch_id: UUID;
  name: string;
  description: string | null;
  sort_order: number;
  is_active: boolean;
}

export interface Category {
  id: UUID;
  menu_id: UUID;
  name: string;
  description: string | null;
  sort_order: number;
  is_active: boolean;
}

export interface Item {
  id: UUID;
  category_id: UUID;
  name: string;
  description: string | null;
  image_url: string | null;
  sort_order: number;
  is_active: boolean;
  /** Present when the item came from an ingested restaurant-data dataset. */
  source_key?: string | null;
  /** Present when a human edited the item in the dashboard. */
  manually_edited_at?: string | null;
}

export interface BranchItem {
  id: UUID;
  branch_id: UUID;
  item_id: UUID;
  price: string;
  currency: string;
  is_available: boolean;
}

export interface CatalogItem extends Item {
  branch_item: BranchItem | null;
}

export interface CatalogCategory extends Category {
  items: CatalogItem[];
}

export interface MenuCatalog extends Menu {
  categories: CatalogCategory[];
}

export interface BranchCreatePayload {
  name: string;
  timezone_name: string;
  brand_id: UUID;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
}

export type OrderStatus =
  | "pending"
  | "accepted"
  | "preparing"
  | "ready"
  | "out_for_delivery"
  | "delivered"
  | "rejected"
  | "cancelled";

export interface OrderItem {
  id: UUID;
  item_id: UUID;
  item_name: string;
  item_description: string | null;
  quantity: number;
  unit_price: string;
  currency: string;
  line_total: string;
}

export interface OrderEvent {
  id: UUID;
  actor_user_id: UUID | null;
  actor_type: string;
  event_type: string;
  previous_status: string | null;
  new_status: string;
  reason: string | null;
  event_metadata: Record<string, unknown> | null;
  created_at: string;
}

export interface StoreOrder {
  id: UUID;
  customer_id: UUID;
  branch_id: UUID;
  store_id: UUID;
  status: OrderStatus;
  payment_status: string;
  payment_method: string;
  customer_phone_e164: string | null;
  customer_note: string | null;
  currency: string;
  subtotal: string;
  delivery_fee: string;
  delivery_fee_source: string;
  total: string;
  delivery_address: string;
  latitude: string;
  longitude: string;
  delivery_status: string | null;
  is_test_order: boolean;
  cancel_request_by: string | null;
  cancel_request_status: string | null;
  cancel_request_reason: string | null;
  created_at: string;
  updated_at: string;
  items: OrderItem[];
  events: OrderEvent[];
}

export interface Courier {
  id: UUID;
  store_id: UUID;
  user_id: UUID;
  display_name: string;
  phone_e164: string;
  is_active: boolean;
  created_at: string;
}
