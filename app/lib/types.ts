/** Types mirroring the backend's public catalog and order contracts (Customer). */

export type Branch = {
  id: string;
  store_id: string;
  brand_id: string;
  name: string;
  address: string | null;
  timezone_name: string;
  latitude: number | null;
  longitude: number | null;
  review_status: string;
  is_active: boolean;
  city: string | null;
  district: string | null;
  contact_label: string | null;
  is_test_data: boolean;
  test_data_retired: boolean;
  data_verification_status: string;
  location_source: string | null;
  test_service_status: "unknown" | "open" | "closed" | "unavailable" | string;
  delivery_radius_m: number | null;
  delivery_fee: string | null;
  delivery_policy_source: string | null;
};

export type PublicItem = {
  id: string;
  name: string;
  description: string | null;
  image_url: string | null;
  price: string;
  currency: string;
  is_available: boolean;
  is_test_data: boolean;
};

export type PublicCategory = {
  id: string;
  name: string;
  items: PublicItem[];
};

export type PublicMenu = {
  id: string;
  name: string;
  categories: PublicCategory[];
};

export type OpeningHour = {
  id: string;
  branch_id: string;
  day_of_week: number;
  opens_at: string;
  closes_at: string;
  is_active: boolean;
  source: string;
  verification_status: string;
};

export type SearchResult = {
  brand_id: string;
  brand_name: string;
  branch_id: string;
  branch_name: string;
  address: string | null;
  branch_city: string | null;
  branch_district: string | null;
  timezone_name: string;
  is_test_data: boolean;
  branch_service_status: string;
  delivery_radius_m: number | null;
  delivery_fee: string | null;
  delivery_fee_currency: string | null;
  delivery_available: boolean | null;
  menu_id: string;
  menu_name: string;
  category_id: string;
  category_name: string;
  item_id: string;
  item_name: string;
  description: string | null;
  image_url: string | null;
  price: string;
  currency: string;
  is_available: boolean;
  distance_m: number | null;
};

export type SearchResponse = {
  query: string;
  results: SearchResult[];
};

export type DeliveryLocation = {
  latitude: number;
  longitude: number;
  label: string;
};

/**
 * The signed-in customer as `/auth/me` returns it. Profile fields are optional
 * so an older backend that only returns the identity fields still type-checks;
 * the UI treats a missing name as an incomplete profile.
 */
export type CustomerUser = {
  id: string;
  phone_e164: string;
  phone_verified_at: string | null;
  global_role: string | null;
  full_name?: string | null;
  profile_completed?: boolean;
  email?: string | null;
  email_verified_at?: string | null;
};

/** `/loyalty/account` — the real points balance, never estimated in the UI. */
export type LoyaltyAccount = {
  customer_id: string;
  points_balance: number;
  lifetime_points: number;
  expiring_soon_points: number;
  tier: { key: string; name: string } | null;
  next_tier: { key: string; name: string } | null;
  points_to_next_tier: number | null;
  min_redeem_points: number;
  redemption_value_per_point: string;
  points_expiry_days: number;
};

/**
 * Counts derived from the customer's real orders. `successful` is delivered
 * only; `failed` is delivery_failed or rejected. Cancelled and in-flight orders
 * are neither, and are reported separately.
 */
export type OrderSummary = {
  total: number;
  successful: number;
  failed: number;
  active: number;
  cancelled: number;
  byStatus: Record<string, number>;
};

export type AppliedPromotion = {
  promotion_id: string;
  name: string;
  code: string | null;
  discount_amount: string;
  delivery_discount: string;
};

export type DeliveryBreakdown = {
  currency: string;
  distance_m: number;
  distance_km: string;
  distance_basis: string;
  base_fee: string;
  included_distance_m: number;
  chargeable_distance_m: number;
  per_km_fee: string;
  distance_charge: string;
  fuel_adjustment: string;
  zone_name: string | null;
  zone_multiplier: string;
  zone_adjustment: string;
  subtotal_before_clamp: string;
  min_fee: string;
  max_fee: string | null;
  total_fee: string;
  free_delivery_applied: boolean;
  clamped: boolean;
  notes: string[];
};

export type OrderQuote = {
  branch_id: string;
  currency: string;
  subtotal: string;
  delivery_fee: string;
  total: string;
  delivery_fee_source: string;
  is_test_order: boolean;
  items: Array<{
    item_id: string;
    item_name: string;
    quantity: number;
    unit_price: string;
    currency: string;
    line_total: string;
    discount_amount?: string;
  }>;
  promotion_discount?: string;
  delivery_discount?: string;
  loyalty_discount?: string;
  discount_total?: string;
  loyalty_points_redeemed?: number;
  delivery_distance_m?: number | null;
  delivery_breakdown?: DeliveryBreakdown | null;
  applied_promotions?: AppliedPromotion[];
  loyalty_points_balance?: number | null;
  max_redeemable_points?: number | null;
  quote_fingerprint?: string | null;
  issued_at?: string | null;
  expires_at?: string | null;
};

export type CustomerOrderStatus =
  | "pending"
  | "accepted"
  | "preparing"
  | "ready"
  | "out_for_delivery"
  | "delivered"
  | "delivery_failed"
  | "rejected"
  | "cancelled";

export type CustomerOrder = {
  id: string;
  status: CustomerOrderStatus;
  payment_status: string;
  currency: string;
  subtotal: string;
  delivery_fee: string;
  total: string;
  delivery_fee_source: string;
  is_test_order: boolean;
  cancel_request_status: string | null;
  cancel_request_by?: string | null;
  cancel_request_reason?: string | null;
  created_at: string;
  items: OrderQuote["items"];
  events: Array<{
    id: string;
    actor_user_id: string;
    actor_type: string;
    actor_name?: string | null;
    actor_phone?: string | null;
    actor_label?: string | null;
    event_type: string;
    previous_status: string | null;
    new_status: string;
    reason: string | null;
    created_at: string;
  }>;
};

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

export interface PartnerBranch {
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

export interface PartnerOpeningHour {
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

/** A delivery offer visible to couriers before they accept it. */
export interface CourierOffer {
  id: UUID;
  order_id: UUID;
  order_status: string;
  status: string;
  total: string;
  currency: string;
  item_count: number;
  delivery_address: string;
  delivery_latitude: string;
  delivery_longitude: string;
  payment_method: string | null;
  created_at: string;
  expires_at: string | null;
}

/** A delivery assigned to a courier, with live tracking state. */
export interface CourierDelivery {
  order_id: UUID;
  order_status: string;
  state: "assigned" | "picked_up" | "delivered" | "cancelled" | "delivery_failed";
  courier: { id: UUID; phone_e164: string };
  assigned_at: string;
  accepted_at: string | null;
  picked_up_at: string | null;
  delivered_at: string | null;
  latest_location: { latitude: string; longitude: string; accuracy_m: string | null; recorded_at: string } | null;
  delivery_address: string | null;
  delivery_latitude: string | null;
  delivery_longitude: string | null;
  branch_latitude: string | null;
  branch_longitude: string | null;
  branch_name: string | null;
  total: string | null;
  currency: string | null;
  item_count: number | null;
  remaining_distance_m: number | null;
  estimated_minutes_remaining: number | null;
  eta_basis: string | null;
}

/** Courier wallet snapshot. */
export interface CourierWallet {
  balance: string;
  currency: string;
  limit: string;
  release_threshold: string;
  blocked: boolean;
  wallet_blocked_at: string | null;
  transactions: Array<{
    kind: "cod_collection" | "cash_settlement";
    id: UUID;
    order_id: UUID | null;
    direction: "collected" | "settled";
    amount: string;
    currency: string;
    status: string;
    occurred_at: string;
    reference: string | null;
  }>;
}

/** Courier availability status. */
export interface CourierAvailability {
  status: "online" | "offline";
  receiving_offers: boolean;
  wallet: { balance: string; currency: string; limit: string; release_threshold: string };
  wallet_blocked: boolean;
  blocked_reasons: string[];
}

/** COD collection record. */
export interface CodCollection {
  id: UUID;
  order_id: UUID;
  courier_id: UUID;
  expected_amount: string;
  collected_amount: string;
  currency: string;
  status: string;
  collected_at: string;
  wallet_balance: string;
  wallet_blocked: boolean;
}

/** Cash settlement declaration. */
export interface CashSettlement {
  id: UUID;
  courier_id: UUID;
  amount: string;
  currency: string;
  status: string;
  transfer_reference: string | null;
  note: string | null;
  created_at: string;
  confirmed_at: string | null;
  wallet_balance: string | null;
  wallet_blocked: boolean | null;
}