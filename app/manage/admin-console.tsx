"use client";

import {
  ArrowDownLeft,
  ArrowUpRight,
  BadgePercent,
  Building2,
  Check,
  ChevronDown,
  CircleAlert,
  ClipboardList,
  Clock3,
  FileSearch,
  Landmark,
  LogOut,
  MapPin,
  Plus,
  ShieldCheck,
  Store,
  Utensils,
  Users,
} from "lucide-react";
import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  isChallengeExpired,
  readMfaChallenge,
  secondsRemaining,
} from "@/app/lib/mfa-challenge";
import {
  AdminOrdersSection,
  AdminUsersSection,
  BrandMembershipsSection,
  HourExceptionsSection,
  RbacSection,
  type AdminOrderDetail,
  type AdminOrderItem,
  type AdminUserDetail,
  type AdminUserItem,
  type BrandMembership,
  type HourException,
  type Page,
  type Permission,
  type RbacRole,
} from "./admin-console-advanced";
import styles from "./admin-console.module.css";

type Brand = {
  id: string;
  name: string;
  description: string | null;
  review_status: string;
  is_active: boolean;
};

type Branch = {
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
};

type DeliveryZone = {
  id: string;
  branch_id: string;
  name: string;
  boundary: { type: string; coordinates: unknown };
  fee_multiplier: string;
  min_fee: string | null;
  max_fee: string | null;
  is_active: boolean;
  created_at: string;
};

type Menu = {
  id: string;
  name: string;
  description: string | null;
  sort_order: number;
  is_active: boolean;
};

type OpeningHour = {
  id: string;
  branch_id: string;
  day_of_week: number;
  opens_at: string;
  closes_at: string;
  is_active: boolean;
  source: string;
  verification_status: "proposed" | "confirmed" | "rejected";
};

type SourceImportBatch = {
  id: string;
  source_path: string;
  source_sha256: string;
  parser_version: string;
  status: string;
  restaurant_count: number;
  menu_count: number;
  item_count: number;
  created_at: string;
};

type SourceRestaurant = {
  id: string;
  batch_id: string;
  source_line: number;
  source_name: string;
  review_flags: string[];
  review_status: string;
  hours_proposal_type: string | null;
  hours_proposal_status: string;
  hours_proposal_source: string | null;
  hours_proposal: Array<{
    day_of_week: number;
    opens_at: string;
    closes_at: string;
    overnight: boolean;
    confirmed: boolean;
  }> | null;
  item_count: number;
  items_missing_price_count: number;
};

type SourceCatalogItem = {
  id: string;
  batch_id: string;
  restaurant_id: string;
  menu_id: string | null;
  source_line: number;
  source_end_line: number;
  source_label: string | null;
  source_body: string;
  source_raw: string;
  source_record_sha256: string;
  price_amount: string | null;
  currency: string | null;
  price_source_text: string | null;
  price_parse_status: string;
  review_status: string;
  review_flags: string[];
};

type SourceMenu = {
  id: string;
  batch_id: string;
  restaurant_id: string;
  source_line: number;
  source_name: string;
  review_status: string;
};

type StoreRole = {
  id: string;
  key: string;
  name: string;
  is_active: boolean;
};

type StoreStaffMember = {
  id: string;
  store_id: string;
  user_id: string;
  phone_e164: string;
  store_role_id: string;
  store_role_key: string;
  store_role_name: string;
  status: "active" | "suspended" | "revoked";
  created_at: string;
};

type StoreInvitation = {
  id: string;
  phone_e164: string;
  store_id: string | null;
  store_role_id: string | null;
  expires_at: string;
  accepted_at: string | null;
  cancelled_at: string | null;
  is_expired: boolean;
};

type StoreInvitationResponse = Omit<StoreInvitation, "is_expired">;

type IssuedInvitation = {
  token: string;
  phone_e164: string;
  expires_at: string;
};

type MenuCatalog = Menu & {
  categories: Array<{
    id: string;
    name: string;
    description: string | null;
    sort_order: number;
    is_active: boolean;
    items: Array<{
      id: string;
      name: string;
      description: string | null;
      image_url: string | null;
      sort_order: number;
      is_active: boolean;
      branch_item: {
        price: string;
        currency: string;
        is_available: boolean;
      } | null;
    }>;
  }>;
};

type Section =
  | "brands"
  | "catalog"
  | "hours"
  | "staff"
  | "source"
  | "users"
  | "orders"
  | "rbac"
  | "brandMemberships"
  | "zones";

type ApiOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
};

const ADMIN_ERROR_MESSAGES: Record<string, string> = {
  "MFA verification failed.": "رمز التحقق غير صالح أو انتهت صلاحيته. سجّل الدخول من جديد.",
  "MFA verification is temporarily unavailable.": "التحقق متعدد العوامل غير متاح حالياً.",
  "Administrative MFA is required.": "هذا الإجراء يتطلب تحققاً إدارياً متعدد العوامل.",
  "Administrative MFA is not configured.": "التحقق الإداري متعدد العوامل غير مفعّل في هذه البيئة.",
  "Insufficient permissions.": "حسابك لا يملك الصلاحية المطلوبة لهذا الإجراء.",
  "Insufficient finance permissions.": "حسابك لا يملك الصلاحية المالية المطلوبة.",
  "One or more permissions are unavailable.": "واحدة أو أكثر من الصلاحيات غير متاحة.",
  "One or more permissions cannot be assigned to store roles.": "لا يمكن منح واحدة أو أكثر من هذه الصلاحيات لأدوار المتاجر.",
  "The last active administrator cannot be deactivated.": "لا يمكن إيقاف آخر مدير نشط.",
  "Test orders are available only in sofra_test.": "الطلبات متاحة فقط في بيئة الاختبار.",
  "Unsupported request path.": "المسار المطلوب غير مدعوم.",
  "Unsupported query parameter.": "أحد معاملات الطلب غير مدعوم.",
  "Request body is too large.": "حجم الطلب كبير جداً.",
};

const sourceReviewFlagLabels: Record<string, string> = {
  branch_identity_missing: "هوية الفرع غير محددة",
  address_missing: "العنوان غير موجود",
  coordinates_missing: "الإحداثيات غير موجودة",
  contact_missing: "رقم التواصل غير موجود",
  confirmed_hours_missing: "ساعات مؤكدة غير موجودة",
  structured_categories_missing: "الأقسام غير منظمة في المصدر",
  branch_availability_missing: "توفر الفرع غير معلوم",
};

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    // Sign-in/MFA failures carry a specific, user-actionable message that
    // must not be flattened into the generic session-expired text.
    readonly preserveMessage = false,
  ) {
    super(message);
  }
}

async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const response = await fetch(`/api/console${path}`, {
    method: options.method ?? "GET",
    headers: options.body === undefined ? undefined : { "content-type": "application/json" },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    cache: "no-store",
  });
  const text = await response.text();
  let payload: unknown;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch (error) {
      if (error instanceof SyntaxError) {
        throw new ApiError("وصل رد غير مفهوم من الخدمة.", response.status);
      }
      throw error;
    }
  }
  if (!response.ok) {
    const detail =
      typeof payload === "object" && payload !== null && "detail" in payload
        ? (payload as { detail: unknown }).detail
        : null;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail
              .map((item) =>
                typeof item === "object" && item !== null && "msg" in item
                  ? String((item as { msg: unknown }).msg)
                  : "",
              )
              .filter(Boolean)
              .join("، ")
          : `تعذر إكمال العملية (رمز ${response.status}).`;
    throw new ApiError(message, response.status);
  }
  return payload as T;
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.preserveMessage) return error.message;
    if (error.status === 401) return "انتهت الجلسة. سجّل الدخول مجدداً.";
    if (error.status === 403) return ADMIN_ERROR_MESSAGES[error.message] ?? "حسابك لا يملك الصلاحية المطلوبة لهذا الإجراء.";
    return ADMIN_ERROR_MESSAGES[error.message] ?? error.message;
  }
  if (error instanceof TypeError) return "تعذر الاتصال بالخدمة. تحقق من اتصال الشبكة.";
  if (error instanceof Error) return error.message;
  return "حدث خطأ غير متوقع.";
}

function sectionTitle(section: Section) {
  switch (section) {
    case "brands": return "العلامات والفروع";
    case "catalog": return "القوائم والأصناف";
    case "hours": return "ساعات العمل";
    case "staff": return "الموظفون";
    case "users": return "المستخدمون";
    case "orders": return "الطلبات";
    case "rbac": return "الصلاحيات";
    case "brandMemberships": return "عضويات العلامات";
    default: return "مراجعة بيانات المصدر";
  }
}

function reviewLabel(status: string) {
  switch (status) {
    case "approved":
      return "معتمد";
    case "pending_review":
      return "بانتظار المراجعة";
    case "rejected":
      return "مرفوض";
    default:
      return "مسودة";
  }
}

const weekdays = ["الأحد", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت"];

export default function AdminConsole() {
  const [authenticated, setAuthenticated] = useState(false);
  const [checkingSession, setCheckingSession] = useState(true);
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [mfaExpiresAt, setMfaExpiresAt] = useState<number | null>(null);
  const [mfaSeconds, setMfaSeconds] = useState<number | null>(null);
  const [errorMessage, setErrorMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [selectedBrand, setSelectedBrand] = useState<Brand | null>(null);
  const [branches, setBranches] = useState<Branch[]>([]);
  const [selectedBranch, setSelectedBranch] = useState<Branch | null>(null);
  const [zones, setZones] = useState<DeliveryZone[]>([]);
  const [zonesBranchId, setZonesBranchId] = useState<string | null>(null);
  const [menus, setMenus] = useState<Menu[]>([]);
  const [selectedMenu, setSelectedMenu] = useState<Menu | null>(null);
  const [catalog, setCatalog] = useState<MenuCatalog | null>(null);
  const [hours, setHours] = useState<OpeningHour[]>([]);
  const [storeRoles, setStoreRoles] = useState<StoreRole[]>([]);
  const [staffMembers, setStaffMembers] = useState<StoreStaffMember[]>([]);
  const [storeInvitations, setStoreInvitations] = useState<StoreInvitation[]>([]);
  const [issuedInvitation, setIssuedInvitation] = useState<IssuedInvitation | null>(null);
  const [sourceBatches, setSourceBatches] = useState<SourceImportBatch[]>([]);
  const [selectedSourceBatch, setSelectedSourceBatch] = useState<string | null>(null);
  const [sourceRestaurants, setSourceRestaurants] = useState<SourceRestaurant[]>([]);
  const [selectedSourceRestaurant, setSelectedSourceRestaurant] = useState<SourceRestaurant | null>(null);
  const [sourceMenus, setSourceMenus] = useState<SourceMenu[]>([]);
  const [sourceItems, setSourceItems] = useState<SourceCatalogItem[]>([]);
  const [hourExceptions, setHourExceptions] = useState<HourException[]>([]);
  const [adminUsers, setAdminUsers] = useState<Page<AdminUserItem> | null>(null);
  const [usersSearch, setUsersSearch] = useState("");
  const [usersStatus, setUsersStatus] = useState("");
  const [selectedAdminUser, setSelectedAdminUser] = useState<AdminUserDetail | null>(null);
  const [adminOrders, setAdminOrders] = useState<Page<AdminOrderItem> | null>(null);
  const [ordersSearch, setOrdersSearch] = useState("");
  const [ordersStatus, setOrdersStatus] = useState("");
  const [ordersStoreId, setOrdersStoreId] = useState("");
  const [selectedAdminOrder, setSelectedAdminOrder] = useState<AdminOrderDetail | null>(null);
  const [permissions, setPermissions] = useState<Permission[]>([]);
  const [rbacRoles, setRbacRoles] = useState<RbacRole[]>([]);
  const [rbacRoleId, setRbacRoleId] = useState("");
  const [rbacKeys, setRbacKeys] = useState<string[]>([]);
  const [rbacResponse, setRbacResponse] = useState("");
  const [brandMemberships, setBrandMemberships] = useState<BrandMembership[]>([]);
  const [section, setSection] = useState<Section>("brands");

  const PAGE_SIZE = 20;
  const storeOptions = Array.from(
    new Map(branches.map((branch) => [branch.store_id, { id: branch.store_id, name: branch.name }])).values(),
  );

  useEffect(() => {
    if (!challengeToken || mfaExpiresAt === null) return;
    const timer = window.setInterval(() => {
      const left = secondsRemaining(mfaExpiresAt);
      setMfaSeconds(left);
      if (left === 0) {
        setChallengeToken(null);
        setMfaExpiresAt(null);
        setErrorMessage("انتهت صلاحية رمز التحقق. سجّل الدخول من جديد للحصول على رمز جديد.");
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [challengeToken, mfaExpiresAt]);

  const loadBrands = useCallback(async () => {
    const result = await api<Brand[]>("/admin/brands");
    setBrands(result);
    return result;
  }, []);

  const loadBranch = useCallback(async (branch: Branch) => {
    setSelectedBranch(branch);
    setSelectedMenu(null);
    setCatalog(null);
    const [branchMenus, branchHours] = await Promise.all([
      api<Menu[]>(`/branches/${branch.id}/menus`),
      api<OpeningHour[]>(`/branches/${branch.id}/manage/opening-hours`),
    ]);
    setMenus(branchMenus);
    setHours(branchHours);
    setHourExceptions(await api<HourException[]>(`/branches/${branch.id}/opening-hours/exceptions`));
  }, []);

  const loadZones = useCallback(async (branchId: string) => {
    setZonesBranchId(branchId);
    setZones(await api<DeliveryZone[]>(`/branches/${branchId}/delivery-zones`));
  }, []);

  const toggleZone = useCallback(async (zone: DeliveryZone, isActive: boolean) => {
    if (!zonesBranchId) return;
    const response = await fetch(`/api/console/delivery-zones/${zone.id}/status?active=${isActive}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: "{}",
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new ApiError(
        typeof payload?.detail === "string" ? payload.detail : "تعذر تحديث حالة المنطقة.",
        response.status,
      );
    }
    await loadZones(zonesBranchId);
  }, [loadZones, zonesBranchId]);

  const createZone = useCallback(async (body: {
    name: string;
    boundary: { type: string; coordinates: unknown };
    fee_multiplier?: string;
    min_fee?: string | null;
    max_fee?: string | null;
    is_active?: boolean;
  }) => {
    if (!zonesBranchId) return;
    return api<DeliveryZone>(`/branches/${zonesBranchId}/delivery-zones`, {
      method: "POST",
      body,
    });
  }, [zonesBranchId]);

  const loadStaff = useCallback(async (branch: Branch) => {
    const [roles, members, invitations] = await Promise.all([
      api<StoreRole[]>(`/admin/stores/${branch.store_id}/roles`),
      api<StoreStaffMember[]>(`/admin/stores/${branch.store_id}/memberships`),
      api<StoreInvitationResponse[]>(
        `/admin/invitations?store_id=${encodeURIComponent(branch.store_id)}&limit=100`,
      ),
    ]);
    setStoreRoles(roles);
    setStaffMembers(members);
    const now = Date.now();
    setStoreInvitations(
      invitations.map((invitation) => ({
        ...invitation,
        is_expired: Date.parse(invitation.expires_at) <= now,
      })),
    );
  }, []);

  async function loadAdminUsers(offset = 0, search = usersSearch) {
    const result = await api<Page<AdminUserItem>>(
      `/admin/users?search=${encodeURIComponent(search)}&offset=${offset}&limit=${PAGE_SIZE}`,
    );
    setUsersSearch(search);
    setAdminUsers(result);
    setSelectedAdminUser(null);
  }

  async function loadAdminOrders(
    offset = 0,
    search = ordersSearch,
    status = ordersStatus,
    store = ordersStoreId,
  ) {
    const params = new URLSearchParams({
      search,
      offset: String(offset),
      limit: String(PAGE_SIZE),
    });
    if (status) params.set("status", status);
    if (store) params.set("store_id", store);
    const result = await api<Page<AdminOrderItem>>(`/admin/orders?${params}`);
    setOrdersSearch(search);
    setOrdersStatus(status);
    setOrdersStoreId(store);
    setAdminOrders(result);
    setSelectedAdminOrder(null);
  }

  async function loadRbacRoles(storeId: string) {
    const roles = await api<RbacRole[]>(`/admin/stores/${storeId}/roles`);
    setRbacRoles(roles);
    setRbacRoleId("");
    setRbacKeys([]);
    setRbacResponse("");
  }

  async function loadBrandMemberships(brand: Brand | null) {
    if (!brand) {
      setBrandMemberships([]);
      return;
    }
    setBrandMemberships(await api<BrandMembership[]>(`/admin/brands/${brand.id}/memberships`));
  }

  useEffect(() => {
    let active = true;
    void api<unknown>("/auth/me")
      .then(async () => {
        if (!active) return;
        setAuthenticated(true);
        try {
          const result = await loadBrands();
          if (active && result.length > 0) {
            setSelectedBrand(result[0]);
            const branchList = await api<Branch[]>(`/admin/brands/${result[0].id}/branches`);
            if (active) setBranches(branchList);
          }
        } catch (error) {
          // A valid session must not be discarded when the bootstrap
          // catalog load fails (e.g. a partner whose brand list is
          // scoped); surface the error inside the console instead.
          if (active) setErrorMessage(messageOf(error));
        }
      })
      .catch(() => {
        if (active) setAuthenticated(false);
      })
      .finally(() => {
        if (active) setCheckingSession(false);
      });
    return () => {
      active = false;
    };
  }, [loadBrands]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setErrorMessage("");
    setNotice("");
    try {
      await action();
    } catch (error) {
      setErrorMessage(messageOf(error));
    } finally {
      setBusy(false);
    }
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const username = String(form.get("username") ?? "");
    const password = String(form.get("password") ?? "");
    await perform(async () => {
      const response = await fetch("/api/session/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      const payload: unknown = await response.json();
      if (!response.ok) {
        const detail = payload && typeof payload === "object" && "detail" in payload
          ? String((payload as Record<string, unknown>).detail)
          : "";
        if (detail === "Invalid username or password.") {
          throw new ApiError("اسم المستخدم أو كلمة المرور غير صحيحة.", response.status, true);
        }
        throw new ApiError(messageFromPayload(payload, response.status), response.status, true);
      }
      const mfa = readMfaChallenge(payload);
      if (mfa) {
        setChallengeToken(mfa.token);
        setMfaExpiresAt(mfa.expiresAt);
        setMfaSeconds(secondsRemaining(mfa.expiresAt));
      } else {
        await finishSignIn();
      }
    });
  }

  async function verifyMfa(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const code = String(form.get("code") ?? "");
    await perform(async () => {
      if (!challengeToken || isChallengeExpired(mfaExpiresAt)) {
        setChallengeToken(null);
        setMfaExpiresAt(null);
        throw new ApiError("انتهت صلاحية رمز التحقق. سجّل الدخول من جديد.", 401, true);
      }
      const response = await fetch("/api/session/mfa", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ challenge_token: challengeToken, code }),
      });
      const payload: unknown = await response.json();
      if (!response.ok) throw new ApiError(messageFromPayload(payload, response.status), response.status, true);
      setChallengeToken(null);
      setMfaExpiresAt(null);
      await finishSignIn();
    });
  }

  async function finishSignIn() {
    setAuthenticated(true);
    const result = await loadBrands();
    if (result.length > 0) {
      setSelectedBrand(result[0]);
      setBranches(await api<Branch[]>(`/admin/brands/${result[0].id}/branches`));
    }
  }

  async function signOut() {
    await perform(async () => {
      const response = await fetch("/api/session/logout", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: "{}",
      });
      if (!response.ok) throw new ApiError("تعذر إنهاء الجلسة.", response.status);
      setAuthenticated(false);
      setChallengeToken(null);
      setMfaExpiresAt(null);
      setMfaSeconds(null);
      setBrands([]);
      setBranches([]);
      setSelectedBrand(null);
      setSelectedBranch(null);
      setSelectedMenu(null);
      setCatalog(null);
      setStoreRoles([]);
      setStaffMembers([]);
      setStoreInvitations([]);
      setIssuedInvitation(null);
      setSourceBatches([]);
      setSelectedSourceBatch(null);
      setSourceRestaurants([]);
      setSelectedSourceRestaurant(null);
      setSourceMenus([]);
      setSourceItems([]);
      setHourExceptions([]);
      setAdminUsers(null);
      setUsersSearch("");
      setUsersStatus("");
      setSelectedAdminUser(null);
      setAdminOrders(null);
      setOrdersSearch("");
      setOrdersStatus("");
      setOrdersStoreId("");
      setSelectedAdminOrder(null);
      setPermissions([]);
      setRbacRoles([]);
      setRbacRoleId("");
      setRbacKeys([]);
      setRbacResponse("");
      setBrandMemberships([]);
    });
  }

  async function selectBrand(brand: Brand) {
    setSelectedBrand(brand);
    setSelectedBranch(null);
    setSelectedMenu(null);
    setCatalog(null);
    setStoreRoles([]);
    setStaffMembers([]);
    setStoreInvitations([]);
    setIssuedInvitation(null);
    setErrorMessage("");
    try {
      setBranches(await api<Branch[]>(`/admin/brands/${brand.id}/branches`));
    } catch (error) {
      setErrorMessage(messageOf(error));
    }
  }

  async function selectMenu(menu: Menu) {
    if (!selectedBranch) return;
    setSelectedMenu(menu);
    setErrorMessage("");
    try {
      setCatalog(
        await api<MenuCatalog>(
          `/branches/${selectedBranch.id}/menus/${menu.id}/catalog`,
        ),
      );
    } catch (error) {
      setErrorMessage(messageOf(error));
    }
  }

  async function loadSourceBatch(batchId: string) {
    setSelectedSourceBatch(batchId);
    setSourceRestaurants([]);
    setSelectedSourceRestaurant(null);
    setSourceMenus([]);
    setSourceItems([]);
    const restaurants = await api<SourceRestaurant[]>(
      `/admin/source-imports/${batchId}/restaurants?limit=200`,
    );
    setSourceRestaurants(restaurants);
    if (restaurants.length > 0) {
      await loadSourceRestaurant(batchId, restaurants[0]);
    }
  }

  async function loadSourceRestaurant(batchId: string, restaurant: SourceRestaurant) {
    setSelectedSourceRestaurant(restaurant);
    setSourceMenus([]);
    setSourceItems([]);
    const restaurantId = encodeURIComponent(restaurant.id);
    const [menus, items] = await Promise.all([
      api<SourceMenu[]>(
        `/admin/source-imports/${batchId}/menus?restaurant_id=${restaurantId}&limit=200`,
      ),
      api<SourceCatalogItem[]>(
        `/admin/source-imports/${batchId}/items?restaurant_id=${restaurantId}&limit=50`,
      ),
    ]);
    setSourceMenus(menus);
    setSourceItems(items);
  }

  async function openSourceReview() {
    await perform(async () => {
      const batches = await api<SourceImportBatch[]>("/admin/source-imports");
      setSourceBatches(batches);
      if (batches.length === 0) {
        setSelectedSourceBatch(null);
        setSourceRestaurants([]);
        setSelectedSourceRestaurant(null);
        setSourceMenus([]);
        setSourceItems([]);
        return;
      }
      await loadSourceBatch(batches[0].id);
    });
  }

  async function loadMoreSourceItems() {
    if (!selectedSourceBatch || !selectedSourceRestaurant) return;
    await perform(async () => {
      const next = await api<SourceCatalogItem[]>(
        `/admin/source-imports/${selectedSourceBatch}/items?restaurant_id=${encodeURIComponent(selectedSourceRestaurant.id)}&offset=${sourceItems.length}&limit=50`,
      );
      setSourceItems((current) => [...current, ...next]);
    });
  }

  if (checkingSession) {
    return (
      <main className={styles.loadingScreen} dir="rtl">
        <div className={styles.loadingMark}>سُ</div>
        <p>جارٍ تجهيز مساحة سفرة…</p>
      </main>
    );
  }

  if (!authenticated) {
    return (
      <main className={styles.loginPage} dir="rtl">
        <div className={styles.loginVisual}>
          <div className={styles.loginBrand}>
            <span className={styles.brandIcon}><Utensils size={22} /></span>
            <span>سُفرة <small>لأصحاب المطاعم</small></span>
          </div>
          <div className={styles.loginMessage}>
            <span className={styles.eyebrow}>مساحة شركاء سفرة</span>
            <h1>كل تفاصيل مطعمك،<br />في مكان واحد.</h1>
            <p>أدر الفروع والقوائم والأسعار والتوفر من لوحة موحّدة وآمنة.</p>
          </div>
          <div className={styles.visualNote}><Store size={17} /> إدارة الكتالوج والفروع</div>
        </div>
        <section className={styles.loginCard}>
          <div className={styles.mobileBrand}>سُفرة <span>إدارة المطاعم</span></div>
          <span className={styles.eyebrow}>{challengeToken ? "خطوة التحقق" : "مرحباً بعودتك"}</span>
          <h2>{challengeToken ? "تحقق من هويتك" : "تسجيل الدخول"}</h2>
                      <p className={styles.muted}>
            {challengeToken
              ? "أدخل الرمز المؤقت من تطبيق المصادقة لإكمال الدخول."
              : "أدخل اسم المستخدم وكلمة المرور للوصول إلى لوحة إدارة سفرة."}
          </p>
          {errorMessage && <div className={styles.errorBanner}><CircleAlert size={18} />{errorMessage}</div>}
          {challengeToken && mfaSeconds !== null && (
            <div className={styles.noticeBanner} aria-live="polite">
              <Clock3 size={17} /> صالح لمدة {mfaSeconds} ثانية
            </div>
          )}
          {challengeToken ? (
            <form className={styles.formStack} onSubmit={verifyMfa}>
              <label>رمز التحقق
                <input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required autoFocus />
              </label>
              <button className={styles.primaryButton} type="submit" disabled={busy}>
                {busy ? "جارٍ التحقق…" : "تأكيد الدخول"}
              </button>
              <button className={styles.textButton} type="button" onClick={() => {
                setChallengeToken(null);
                setMfaExpiresAt(null);
                setMfaSeconds(null);
                setErrorMessage("");
              }}>
                العودة لتسجيل الدخول
              </button>
            </form>
          ) : (
            <form className={styles.formStack} onSubmit={signIn}>
              <label>اسم المستخدم
                <input name="username" type="text" autoComplete="username" placeholder="sofra.admin" required />
              </label>
              <label>كلمة المرور
                <input name="password" type="password" autoComplete="current-password" required />
              </label>
              <button className={styles.primaryButton} type="submit" disabled={busy}>
                {busy ? "جارٍ تسجيل الدخول…" : "دخول آمن"}
                <ArrowUpRight size={17} />
              </button>
            </form>
          )}
          <div className={styles.securityNote}><span className={styles.securityDot} /> الجلسة محمية بتشفير ومصادقة متعددة العوامل للحسابات الإدارية</div>
        </section>
      </main>
    );
  }

  return (
    <main className={styles.console} dir="rtl">
      <aside className={styles.sidebar}>
        <div className={styles.sidebarBrand}>
          <span className={styles.brandIcon}><Utensils size={21} /></span>
          <span>سُفرة<small>لوحة الشركاء</small></span>
        </div>
        <div className={styles.sidebarLabel}>إدارة النشاط</div>
        <button className={`${styles.navItem} ${section === "brands" ? styles.navActive : ""}`} onClick={() => setSection("brands")}>
          <Building2 size={18} /> العلامات والفروع
        </button>
        <button className={`${styles.navItem} ${section === "catalog" ? styles.navActive : ""}`} onClick={() => setSection("catalog")}>
          <Utensils size={18} /> القوائم والأصناف
        </button>
        <button className={`${styles.navItem} ${section === "hours" ? styles.navActive : ""}`} onClick={() => setSection("hours")}>
          <Clock3 size={18} /> ساعات العمل
        </button>
        <button className={`${styles.navItem} ${section === "staff" ? styles.navActive : ""}`} onClick={() => {
          setSection("staff");
          setIssuedInvitation(null);
          if (selectedBranch) void perform(() => loadStaff(selectedBranch));
        }}>
          <Users size={18} /> الموظفون
        </button>
        <button className={`${styles.navItem} ${section === "users" ? styles.navActive : ""}`} onClick={() => {
          setSection("users");
          void perform(() => loadAdminUsers(0, ""));
        }}>
          <Users size={18} /> المستخدمون
        </button>
        <button className={`${styles.navItem} ${section === "orders" ? styles.navActive : ""}`} onClick={() => {
          setSection("orders");
          void perform(() => loadAdminOrders(0, "", "", ""));
        }}>
          <ClipboardList size={18} /> الطلبات
        </button>
        <button className={`${styles.navItem} ${section === "rbac" ? styles.navActive : ""}`} onClick={() => {
          setSection("rbac");
          void perform(async () => {
            setPermissions(await api<Permission[]>("/admin/permissions"));
            const branch = selectedBranch ?? branches[0];
            if (branch) await loadRbacRoles(branch.store_id);
          });
        }}>
          <ShieldCheck size={18} /> الصلاحيات
        </button>
        <button className={`${styles.navItem} ${section === "brandMemberships" ? styles.navActive : ""}`} onClick={() => {
          setSection("brandMemberships");
          void perform(() => loadBrandMemberships(selectedBrand));
        }}>
          <Building2 size={18} /> عضويات العلامات
        </button>
        <button className={`${styles.navItem} ${section === "source" ? styles.navActive : ""}`} onClick={() => {
          setSection("source");
          void openSourceReview();
        }}>
          <FileSearch size={18} /> مراجعة بيانات المصدر
        </button>
        <button className={`${styles.navItem} ${section === "zones" ? styles.navActive : ""}`} onClick={() => {
          setSection("zones");
          if (selectedBranch) void loadZones(selectedBranch.id);
        }}>
          <MapPin size={18} /> مناطق التوصيل
        </button>
        <a className={styles.navItem} href="/manage/pricing">
          <BadgePercent size={18} /> العروض والتوصيل والولاء
        </a>
        <a className={styles.navItem} href="/manage/finance">
          <Landmark size={18} /> المركز المالي
        </a>
        <div className={styles.sidebarBottom}>
          <div className={styles.accountChip}><span className={styles.avatar}>س</span><span>حساب سفرة<small>جلسة آمنة</small></span></div>
          <button className={styles.signOutButton} onClick={() => void signOut()} disabled={busy}><LogOut size={17} /> تسجيل الخروج</button>
        </div>
      </aside>

      <section className={styles.workspace}>
        <header className={styles.topbar}>
          <div>
            <span className={styles.breadcrumb}>مساحة الشركاء <ArrowDownLeft size={14} /> لوحة الإدارة</span>
            <h1>{sectionTitle(section)}</h1>
          </div>
          <div className={styles.topbarMeta}><span className={styles.onlineDot} /> الاتصال بالخدمة جاهز</div>
        </header>

        {(errorMessage || notice) && (
          <div className={errorMessage ? styles.errorBanner : styles.noticeBanner}>
            {errorMessage ? <CircleAlert size={18} /> : <Check size={18} />}
            {errorMessage || notice}
            <button onClick={() => { setErrorMessage(""); setNotice(""); }} aria-label="إغلاق">×</button>
          </div>
        )}

        {section === "brands" && (
          <BrandsSection
            brands={brands}
            selectedBrand={selectedBrand}
            branches={branches}
            selectedBranch={selectedBranch}
            busy={busy}
            onSelectBrand={selectBrand}
            onSelectBranch={async (branch) => {
              await perform(async () => {
                await loadBranch(branch);
                setSection("catalog");
              });
            }}
            onCreateBrand={(body) => perform(async () => {
              const brand = await api<Brand>("/admin/brands", { method: "POST", body });
              setBrands((current) => [brand, ...current]);
              setSelectedBrand(brand);
              setBranches([]);
              setNotice("تم إنشاء العلامة التجارية.");
            })}
            onReviewBrand={(brand, status) => perform(async () => {
              const updated = await api<Brand>(`/admin/brands/${brand.id}/review`, { method: "PATCH", body: { review_status: status } });
              setBrands((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice(`تم تحديث حالة ${brand.name}.`);
            })}
            onUpdateBrand={(brand, body) => perform(async () => {
              const updated = await api<Brand>(`/admin/brands/${brand.id}`, { method: "PATCH", body });
              setBrands((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice("تم حفظ بيانات العلامة التجارية.");
            })}
            onCreateBranch={(body) => perform(async () => {
              if (!selectedBrand) return;
              const branch = await api<Branch>(`/admin/brands/${selectedBrand.id}/branches`, { method: "POST", body });
              setBranches((current) => [...current, branch]);
              setNotice("تم إنشاء الفرع. أضف موقعه وساعات عمله قبل طلب اعتماده.");
            })}
            onReviewBranch={(branch, status) => perform(async () => {
              const updated = await api<Branch>(`/admin/branches/${branch.id}/review`, { method: "PATCH", body: { review_status: status } });
              setBranches((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice(`تم تحديث حالة الفرع ${branch.name}.`);
            })}
          />
        )}

        {section === "source" && (
          <SourceReviewSection
            batches={sourceBatches}
            selectedBatchId={selectedSourceBatch}
            restaurants={sourceRestaurants}
            selectedRestaurant={selectedSourceRestaurant}
            menus={sourceMenus}
            items={sourceItems}
            busy={busy}
            onSelectBatch={(batchId) => void perform(() => loadSourceBatch(batchId))}
            onSelectRestaurant={(restaurant) => {
              if (selectedSourceBatch) {
                void perform(() => loadSourceRestaurant(selectedSourceBatch, restaurant));
              }
            }}
            onLoadMore={loadMoreSourceItems}
            onRefresh={openSourceReview}
          />
        )}

        {section === "zones" && (
          <ZonesSection
            branches={branches}
            selectedBranch={selectedBranch}
            zones={zones}
            zonesBranchId={zonesBranchId}
            busy={busy}
            onSelectBranch={(branch) => void perform(async () => {
              setSelectedBranch(branch);
              setSelectedMenu(null);
              setCatalog(null);
              await loadZones(branch.id);
            })}
            onCreateZone={createZone}
            onToggleZone={toggleZone}
          />
        )}

        {(section === "catalog" || section === "hours") && (
          <ManagementSection
            section={section}
            brands={brands}
            selectedBrand={selectedBrand}
            branches={branches}
            selectedBranch={selectedBranch}
            menus={menus}
            selectedMenu={selectedMenu}
            catalog={catalog}
            hours={hours}
            hourExceptions={hourExceptions}
            busy={busy}
            onSelectBrand={selectBrand}
            onSelectBranch={(branch) => perform(() => loadBranch(branch))}
            onSelectMenu={selectMenu}
            onCreateMenu={(body) => perform(async () => {
              if (!selectedBranch) return;
              const menu = await api<Menu>(`/branches/${selectedBranch.id}/menus`, { method: "POST", body });
              setMenus((current) => [...current, menu]);
              setNotice("تم إنشاء القائمة.");
            })}
            onCreateCategory={(body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              await api(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/categories`, { method: "POST", body });
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              setNotice("تمت إضافة التصنيف.");
            })}
            onCreateItem={(categoryId, body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              await api(`/branches/${selectedBranch.id}/categories/${categoryId}/items`, { method: "POST", body });
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              setNotice("تمت إضافة الصنف. حدّد سعره وتوفره ليظهر للزبائن.");
            })}
            onSavePrice={(itemId, body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              await api(`/branches/${selectedBranch.id}/items/${itemId}/price`, { method: "PUT", body });
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              setNotice("تم حفظ السعر والتوفر لهذا الفرع.");
            })}
            onToggleActive={(type, id, isActive) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              const path = type === "menu"
                ? `/branches/${selectedBranch.id}/menus/${id}`
                : type === "category"
                  ? `/branches/${selectedBranch.id}/categories/${id}`
                  : `/branches/${selectedBranch.id}/items/${id}`;
              await api(path, { method: "PATCH", body: { is_active: isActive } });
              if (type === "menu") {
                const updated = await api<Menu[]>(`/branches/${selectedBranch.id}/menus`);
                setMenus(updated);
                setSelectedMenu(updated.find((item) => item.id === id) ?? null);
              } else {
                setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              }
              setNotice("تم تحديث حالة النشر.");
            })}
            onUpdateMenu={(menuId, body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              const updated = await api<Menu>(`/branches/${selectedBranch.id}/menus/${menuId}`, { method: "PATCH", body });
              setMenus((current) => current.map((item) => item.id === updated.id ? updated : item));
              setSelectedMenu(updated);
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${updated.id}/catalog`));
              setNotice("تم حفظ بيانات القائمة.");
            })}
            onUpdateCategory={(categoryId, body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              await api(`/branches/${selectedBranch.id}/categories/${categoryId}`, { method: "PATCH", body });
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              setNotice("تم حفظ بيانات التصنيف.");
            })}
            onUpdateItem={(itemId, body) => perform(async () => {
              if (!selectedBranch || !selectedMenu) return;
              await api(`/branches/${selectedBranch.id}/items/${itemId}`, { method: "PATCH", body });
              setCatalog(await api<MenuCatalog>(`/branches/${selectedBranch.id}/menus/${selectedMenu.id}/catalog`));
              setNotice("تم حفظ بيانات الصنف.");
            })}
            onCreateHour={(body) => perform(async () => {
              if (!selectedBranch) return;
              const hour = await api<OpeningHour>(`/branches/${selectedBranch.id}/opening-hours`, { method: "POST", body });
              setHours((current) => [...current, hour].sort((a, b) => a.day_of_week - b.day_of_week || a.opens_at.localeCompare(b.opens_at)));
              setNotice("تمت إضافة فترة الدوام.");
            })}
            onToggleHour={(hour, isActive) => perform(async () => {
              if (!selectedBranch) return;
              const updated = await api<OpeningHour>(`/branches/${selectedBranch.id}/opening-hours/${hour.id}`, { method: "PATCH", body: { is_active: isActive } });
              setHours((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice("تم تحديث فترة الدوام.");
            })}
            onVerifyHour={(hour, verificationStatus) => perform(async () => {
              if (!selectedBranch) return;
              const updated = await api<OpeningHour>(`/branches/${selectedBranch.id}/opening-hours/${hour.id}`, {
                method: "PATCH",
                body: { verification_status: verificationStatus },
              });
              setHours((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice(verificationStatus === "confirmed" ? "تم تأكيد ساعات العمل." : "تم رفض فترة الدوام.");
            })}
            onUpdateBranch={(body) => perform(async () => {
              if (!selectedBranch) return;
              let updated = selectedBranch;
              if (body.name || body.address !== undefined) {
                updated = await api<Branch>(`/branches/${selectedBranch.id}/profile`, { method: "PATCH", body: { name: body.name, address: body.address } });
              }
              if (body.timezone_name) {
                updated = await api<Branch>(`/branches/${selectedBranch.id}/settings`, { method: "PATCH", body: { timezone_name: body.timezone_name } });
              }
              if (body.latitude !== undefined && body.longitude !== undefined) {
                updated = await api<Branch>(`/branches/${selectedBranch.id}/location`, { method: "PUT", body: { latitude: body.latitude, longitude: body.longitude } });
              }
              setSelectedBranch(updated);
              setBranches((current) => current.map((item) => item.id === updated.id ? updated : item));
              setNotice("تم حفظ بيانات الفرع.");
            })}
            onSelectExceptionBranch={(branchId) => void perform(async () => {
              const branch = branches.find((item) => item.id === branchId);
              if (branch) await loadBranch(branch);
            })}
            onCreateHourException={(body) => void perform(async () => {
              if (!selectedBranch) return;
              await api(`/branches/${selectedBranch.id}/opening-hours/exceptions`, { method: "POST", body });
              setHourExceptions(await api<HourException[]>(`/branches/${selectedBranch.id}/opening-hours/exceptions`));
              setNotice("تمت إضافة استثناء ساعات العمل.");
            })}
            onUpdateHourException={(exception, body) => void perform(async () => {
              if (!selectedBranch) return;
              await api(`/branches/${selectedBranch.id}/opening-hours/exceptions/${exception.id}`, { method: "PATCH", body });
              setHourExceptions(await api<HourException[]>(`/branches/${selectedBranch.id}/opening-hours/exceptions`));
              setNotice("تم تحديث استثناء ساعات العمل.");
            })}
          />
        )}

        {section === "staff" && (
          <StaffSection
            brands={brands}
            selectedBrand={selectedBrand}
            branches={branches}
            selectedBranch={selectedBranch}
            roles={storeRoles}
            members={staffMembers}
            invitations={storeInvitations}
            issuedInvitation={issuedInvitation}
            busy={busy}
            onSelectBrand={selectBrand}
            onSelectBranch={(branch) => perform(async () => {
              setSelectedBranch(branch);
              setSelectedMenu(null);
              setCatalog(null);
              await loadStaff(branch);
            })}
            onInvite={(phone, roleId) => perform(async () => {
              if (!selectedBranch) return;
              const issued = await api<IssuedInvitation>("/admin/invitations", {
                method: "POST",
                body: {
                  phone,
                  store_id: selectedBranch.store_id,
                  store_role_id: roleId,
                },
              });
              setIssuedInvitation(issued);
              await loadStaff(selectedBranch);
              setNotice("أُنشئت الدعوة. انسخ رمزها وسلّمه عبر قناة معتمدة؛ لا يتم إرسال SMS تلقائياً.");
            })}
            onUpdateMembership={(member, update) => perform(async () => {
              await api(
                `/admin/stores/${member.store_id}/memberships/${member.id}`,
                { method: "PATCH", body: update },
              );
              if (selectedBranch) await loadStaff(selectedBranch);
              setNotice("تم تحديث عضوية الموظف.");
            })}
            onCancelInvitation={(invitation) => perform(async () => {
              await api(`/admin/invitations/${invitation.id}/cancel`, { method: "POST", body: {} });
              if (selectedBranch) await loadStaff(selectedBranch);
              setNotice("تم إلغاء الدعوة.");
            })}
          />
        )}

        {section === "users" && (
          <AdminUsersSection
            page={adminUsers}
            loading={!adminUsers}
            search={usersSearch}
            status={usersStatus}
            selected={selectedAdminUser}
            busy={busy}
            onSearch={(search) => void perform(() => loadAdminUsers(0, search))}
            onStatus={setUsersStatus}
            onPage={(offset) => void perform(() => loadAdminUsers(offset))}
            onSelect={(user) => void perform(async () => {
              setSelectedAdminUser(await api<AdminUserDetail>(`/admin/users/${user.id}`));
            })}
            onStatusChange={(user, status) => void perform(async () => {
              const result = await api<{ user_id: string; status: string }>(
                `/admin/users/${user.id}/status`,
                { method: "PATCH", body: { status } },
              );
              setSelectedAdminUser((current) => current?.id === user.id ? { ...current, status: result.status } : current);
              setAdminUsers((current) => current ? {
                ...current,
                items: current.items.map((item) => item.id === user.id ? { ...item, status: result.status } : item),
              } : current);
              setNotice("تم تحديث حالة الحساب.");
            })}
            onCreate={(payload) => void perform(async () => {
              const created = await api<AdminUserDetail>(`/admin/users`, { method: "POST", body: payload });
              setSelectedAdminUser(created);
              setNotice(payload.global_role_key === "courier" ? "تم إنشاء حساب المندوب." : "تم إنشاء الحساب.");
              await loadAdminUsers(0, usersSearch);
            })}
            onEdit={(userId, payload) => void perform(async () => {
              const updated = await api<AdminUserDetail>(`/admin/users/${userId}`, { method: "PATCH", body: payload });
              setSelectedAdminUser(updated);
              setNotice("تم حفظ تعديل الحساب.");
              await loadAdminUsers(0, usersSearch);
            })}
            onResetPassword={(userId, password) => void perform(async () => {
              await api(`/admin/users/${userId}/reset-password`, { method: "POST", body: { password } });
              setNotice("تمت إعادة تعيين كلمة المرور وإنهاء الجلسات.");
            })}
          />
        )}

        {section === "orders" && (
          <AdminOrdersSection
            page={adminOrders}
            loading={!adminOrders}
            search={ordersSearch}
            status={ordersStatus}
            storeId={ordersStoreId}
            stores={storeOptions}
            selected={selectedAdminOrder}
            busy={busy}
            onSearch={(search) => void perform(() => loadAdminOrders(0, search))}
            onStatus={(status) => { setOrdersStatus(status); void perform(() => loadAdminOrders(0, ordersSearch, status)); }}
            onStore={(storeId) => { setOrdersStoreId(storeId); void perform(() => loadAdminOrders(0, ordersSearch, ordersStatus, storeId)); }}
            onPage={(offset) => void perform(() => loadAdminOrders(offset))}
            onSelect={(orderId) => void perform(async () => {
              setSelectedAdminOrder(await api<AdminOrderDetail>(`/admin/orders/${orderId}`));
            })}
            onStatusChange={(orderId, status, reason) => void perform(async () => {
              const updated = await api<AdminOrderDetail>(`/admin/orders/${orderId}/status`, {
                method: "PATCH",
                body: { status, ...(reason ? { reason } : {}) },
              });
              setSelectedAdminOrder(updated);
              setAdminOrders((current) => current ? {
                ...current,
                items: current.items.map((item) => item.id === orderId ? { ...item, status: updated.status } : item),
              } : current);
              setNotice(`تم تحديث حالة الطلب إلى ${status}.`);
            })}
            onDispatch={(orderId) => void perform(async () => {
              const tracking = await api<{ courier_id?: string | null; state?: string; order_id: string }>(
                `/orders/${orderId}/courier-dispatch`,
                { method: "POST" },
              );
              setNotice(tracking?.courier_id ? `تم إرسال عرض التوصيل للمندوب.` : "تم توزيع الطلب.");
            })}
          />
        )}

        {section === "rbac" && (
          <RbacSection
            stores={storeOptions}
            roles={rbacRoles}
            permissions={permissions}
            selectedRoleId={rbacRoleId}
            selectedKeys={rbacKeys}
            response={rbacResponse}
            busy={busy}
            onSelectStore={(storeId) => void perform(() => loadRbacRoles(storeId))}
            onSelectRole={(roleId) => {
              const chosen = rbacRoles.find((role) => role.id === roleId);
              setRbacRoleId(roleId);
              setRbacKeys(chosen?.permission_keys ?? []);
              setRbacResponse("");
            }}
            onToggleKey={(key) => setRbacKeys((current) => current.includes(key) ? current.filter((item) => item !== key) : [...current, key])}
            onSave={() => void perform(async () => {
              if (!rbacRoleId) throw new ApiError("اختر دوراً أولاً.", 422);
              const permissionIds = permissions
                .filter((permission) => rbacKeys.includes(permission.key))
                .map((permission) => permission.id);
              if (permissionIds.length !== rbacKeys.length) {
                throw new ApiError("بعض الصلاحيات المحددة غير متاحة.", 422);
              }
              const result: unknown = await api(`/admin/store-roles/${rbacRoleId}/permissions`, {
                method: "PUT",
                body: { permission_ids: permissionIds },
              });
              setRbacResponse(JSON.stringify(result));
              setRbacRoles((current) => current.map((role) => role.id === rbacRoleId ? { ...role, permission_keys: [...rbacKeys] } : role));
              setNotice("تم حفظ صلاحيات الدور.");
            })}
          />
        )}

        {section === "brandMemberships" && (
          <BrandMembershipsSection
            brandName={selectedBrand?.name ?? null}
            branches={branches}
            memberships={brandMemberships}
            busy={busy}
            onCreate={(userId, roleKey, branchIds) => void perform(async () => {
              if (!selectedBrand) return;
              await api(`/admin/brands/${selectedBrand.id}/memberships`, {
                method: "POST",
                body: { user_id: userId, role_key: roleKey, branch_ids: branchIds },
              });
              await loadBrandMemberships(selectedBrand);
              setNotice("تم منح عضوية العلامة.");
            })}
            onUpdate={(membership, update) => void perform(async () => {
              if (!selectedBrand) return;
              await api(`/admin/brands/${selectedBrand.id}/memberships/${membership.id}`, {
                method: "PATCH",
                body: update,
              });
              await loadBrandMemberships(selectedBrand);
              setNotice("تم تحديث عضوية العلامة.");
            })}
          />
        )}
      </section>
    </main>
  );
}

function messageFromPayload(payload: unknown, status: number) {
  if (typeof payload === "object" && payload !== null && "detail" in payload) {
    const detail = (payload as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const messages = detail
        .map((item) => typeof item === "object" && item !== null && "msg" in item ? String((item as { msg: unknown }).msg) : "")
        .filter(Boolean);
      if (messages.length > 0) return messages.join("، ");
    }
  }
  return `تعذر تسجيل الدخول (رمز ${status}).`;
}

type BrandsSectionProps = {
  brands: Brand[];
  selectedBrand: Brand | null;
  branches: Branch[];
  selectedBranch: Branch | null;
  busy: boolean;
  onSelectBrand: (brand: Brand) => void;
  onSelectBranch: (branch: Branch) => void;
  onCreateBrand: (body: { name: string; description: string }) => void;
  onUpdateBrand: (brand: Brand, body: { name: string; description: string }) => void;
  onReviewBrand: (brand: Brand, status: string) => void;
  onCreateBranch: (body: Record<string, unknown>) => void;
  onReviewBranch: (branch: Branch, status: string) => void;
};

function BrandsSection(props: BrandsSectionProps) {
  const {
    brands, selectedBrand, branches, selectedBranch, busy, onSelectBrand,
    onSelectBranch, onCreateBrand, onReviewBrand, onUpdateBrand, onCreateBranch, onReviewBranch,
  } = props;
  return (
    <div className={styles.pageGrid}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>ملف النشاط</span><h2>علاماتك التجارية</h2></div>
          <span className={styles.countBadge}>{brands.length} علامة</span>
        </div>
        <form className={styles.inlineForm} onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          onCreateBrand({ name: String(data.get("name") ?? ""), description: String(data.get("description") ?? "") });
          event.currentTarget.reset();
        }}>
          <input name="name" placeholder="اسم العلامة الجديدة" required maxLength={160} />
          <input name="description" placeholder="وصف مختصر (اختياري)" maxLength={4000} />
          <button className={styles.iconButton} type="submit" disabled={busy} aria-label="إضافة علامة"><Plus size={19} /></button>
        </form>
        <div className={styles.listStack}>
          {brands.map((brand) => (
            <article key={brand.id} className={`${styles.brandCard} ${selectedBrand?.id === brand.id ? styles.brandSelected : ""}`}>
              <button className={styles.brandSelect} onClick={() => onSelectBrand(brand)}>
                <span className={styles.logoTile}><Store size={19} /></span>
                <span className={styles.cardText}><strong>{brand.name}</strong><small>{brand.description || "لا يوجد وصف"}</small></span>
                <span className={`${styles.statusPill} ${brand.review_status === "approved" ? styles.statusGood : ""}`}>{reviewLabel(brand.review_status)}</span>
              </button>
              <div className={styles.cardActions}>
                <details className={styles.editDetails}>
                  <summary>تعديل البيانات</summary>
                  <form className={styles.editForm} onSubmit={(event) => {
                    event.preventDefault();
                    const data = new FormData(event.currentTarget);
                    onUpdateBrand(brand, {
                      name: String(data.get("name") ?? ""),
                      description: String(data.get("description") ?? ""),
                    });
                  }}>
                    <input name="name" defaultValue={brand.name} required maxLength={160} aria-label="اسم العلامة" />
                    <input name="description" defaultValue={brand.description ?? ""} maxLength={4000} aria-label="وصف العلامة" />
                    <button className={styles.smallAction} type="submit" disabled={busy}>حفظ</button>
                  </form>
                </details>
                {brand.review_status !== "approved" && <button className={styles.smallAction} disabled={busy} onClick={() => onReviewBrand(brand, "approved")}>اعتماد العلامة</button>}
                {brand.review_status !== "pending_review" && <button className={styles.smallAction} disabled={busy} onClick={() => onReviewBrand(brand, "pending_review")}>إرسال للمراجعة</button>}
                {brand.review_status === "approved" && <button className={styles.smallAction} disabled={busy} onClick={() => onReviewBrand(brand, "rejected")}>إيقاف النشر</button>}
              </div>
            </article>
          ))}
          {brands.length === 0 && <div className={styles.emptyState}><Building2 size={24} /><strong>ابدأ بعلامتك الأولى</strong><span>أنشئ العلامة التجارية لتضيف فروعها وقوائمها.</span></div>}
        </div>
      </section>

      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>{selectedBrand?.name ?? "اختر علامة تجارية"}</span><h2>الفروع</h2></div>
          <span className={styles.countBadge}>{branches.length} فرع</span>
        </div>
        {selectedBrand && <form className={styles.branchForm} onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const latitude = String(data.get("latitude") ?? "").trim();
          const longitude = String(data.get("longitude") ?? "").trim();
          onCreateBranch({
            name: String(data.get("name") ?? ""),
            address: String(data.get("address") ?? "") || null,
            timezone_name: String(data.get("timezone_name") ?? ""),
            ...(latitude && longitude ? { latitude: Number(latitude), longitude: Number(longitude) } : {}),
          });
          event.currentTarget.reset();
        }}>
          <strong>إضافة فرع</strong>
          <div className={styles.formRow}><input name="name" placeholder="اسم الفرع" required maxLength={160} /><input name="address" placeholder="العنوان" maxLength={512} /></div>
          <div className={styles.formRow}><input name="timezone_name" defaultValue="Asia/Amman" aria-label="المنطقة الزمنية" required /><input name="latitude" type="number" step="any" min="-90" max="90" placeholder="خط العرض (اختياري)" /><input name="longitude" type="number" step="any" min="-180" max="180" placeholder="خط الطول (اختياري)" /></div>
          <button className={styles.secondaryButton} type="submit" disabled={busy}><Plus size={16} /> إنشاء الفرع</button>
        </form>}
        <div className={styles.listStack}>
          {branches.map((branch) => (
            <article className={styles.branchCard} key={branch.id}>
              <button className={styles.branchSelect} onClick={() => onSelectBranch(branch)}>
                <span className={styles.branchPin}><MapPin size={18} /></span>
                <span className={styles.cardText}><strong>{branch.name}</strong><small>{branch.address || branch.timezone_name}</small></span>
                <span className={`${styles.statusPill} ${branch.review_status === "approved" ? styles.statusGood : ""}`}>{reviewLabel(branch.review_status)}</span>
                <ChevronDown className={styles.selectArrow} size={16} />
              </button>
              <div className={styles.branchMeta}>
                <span><Clock3 size={14} />{branch.timezone_name}</span>
                <span><MapPin size={14} />{branch.latitude != null && branch.longitude != null ? `${branch.latitude.toFixed(4)}, ${branch.longitude.toFixed(4)}` : "الموقع غير محدد"}</span>
              </div>
              <div className={styles.cardActions}>
                {branch.review_status !== "approved" && <button className={styles.smallAction} disabled={busy || branch.latitude == null} title={branch.latitude == null ? "أضف الموقع وساعات العمل أولاً" : ""} onClick={() => onReviewBranch(branch, "approved")}>اعتماد الفرع</button>}
                {branch.review_status !== "pending_review" && <button className={styles.smallAction} disabled={busy} onClick={() => onReviewBranch(branch, "pending_review")}>إرسال للمراجعة</button>}
                {branch.review_status === "approved" && <button className={styles.smallAction} disabled={busy} onClick={() => onReviewBranch(branch, "rejected")}>إيقاف النشر</button>}
              </div>
            </article>
          ))}
          {selectedBrand && branches.length === 0 && <div className={styles.emptyState}><MapPin size={24} /><strong>لا توجد فروع بعد</strong><span>أضف فرعاً ثم حدّد الموقع وساعات العمل قبل اعتماده.</span></div>}
          {selectedBranch && <button className={styles.selectedBranchLink} onClick={() => onSelectBranch(selectedBranch)}><ArrowUpRight size={16} /> فتح إدارة {selectedBranch.name}</button>}
        </div>
      </section>
    </div>
  );
}

type ManagementSectionProps = {
  section: "catalog" | "hours";
  brands: Brand[];
  selectedBrand: Brand | null;
  branches: Branch[];
  selectedBranch: Branch | null;
  menus: Menu[];
  selectedMenu: Menu | null;
  catalog: MenuCatalog | null;
  hours: OpeningHour[];
  hourExceptions: HourException[];
  busy: boolean;
  onSelectBrand: (brand: Brand) => void;
  onSelectBranch: (branch: Branch) => void;
  onSelectMenu: (menu: Menu) => void;
  onCreateMenu: (body: unknown) => void;
  onCreateCategory: (body: unknown) => void;
  onCreateItem: (categoryId: string, body: unknown) => void;
  onSavePrice: (itemId: string, body: unknown) => void;
  onToggleActive: (type: "menu" | "category" | "item", id: string, active: boolean) => void;
  onUpdateMenu: (menuId: string, body: unknown) => void;
  onUpdateCategory: (categoryId: string, body: unknown) => void;
  onUpdateItem: (itemId: string, body: unknown) => void;
  onCreateHour: (body: unknown) => void;
  onToggleHour: (hour: OpeningHour, active: boolean) => void;
  onVerifyHour: (hour: OpeningHour, status: "confirmed" | "rejected") => void;
  onUpdateBranch: (body: Record<string, unknown>) => void;
  onSelectExceptionBranch: (branchId: string) => void;
  onCreateHourException: (body: Record<string, unknown>) => void;
  onUpdateHourException: (exception: HourException, body: Record<string, unknown>) => void;
};

function ManagementSection(props: ManagementSectionProps) {
  const {
    section, brands, selectedBrand, branches, selectedBranch, menus, selectedMenu,
    catalog, hours, hourExceptions, busy, onSelectBrand, onSelectBranch, onSelectMenu,
    onCreateMenu, onCreateCategory, onCreateItem, onSavePrice, onToggleActive,
    onUpdateMenu, onUpdateCategory, onUpdateItem,
    onCreateHour, onToggleHour, onVerifyHour, onUpdateBranch,
    onSelectExceptionBranch, onCreateHourException, onUpdateHourException,
  } = props;
  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>تحديد النطاق</span><h2>العلامة والفرع</h2></div></div>
        <label className={styles.selectLabel}>العلامة التجارية
          <select value={selectedBrand?.id ?? ""} onChange={(event) => {
            const brand = brands.find((item) => item.id === event.target.value);
            if (brand) onSelectBrand(brand);
          }}>
            <option value="">اختر العلامة</option>
            {brands.map((brand) => <option key={brand.id} value={brand.id}>{brand.name}</option>)}
          </select>
        </label>
        <label className={styles.selectLabel}>الفرع
          <select value={selectedBranch?.id ?? ""} onChange={(event) => {
            const branch = branches.find((item) => item.id === event.target.value);
            if (branch) onSelectBranch(branch);
          }}>
            <option value="">اختر الفرع</option>
            {branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
          </select>
        </label>
        {section === "catalog" && <>
          <div className={styles.divider} />
          <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>الكتالوج</span><h2>القوائم</h2></div></div>
          <form className={styles.formStack} onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            onCreateMenu({ name: String(data.get("name") ?? ""), description: String(data.get("description") ?? "") || null });
            event.currentTarget.reset();
          }}>
            <input name="name" placeholder="اسم القائمة الجديدة" required maxLength={120} />
            <input name="description" placeholder="وصف (اختياري)" maxLength={512} />
            <button className={styles.secondaryButton} type="submit" disabled={busy || !selectedBranch}><Plus size={16} /> إضافة قائمة</button>
          </form>
          <div className={styles.menuList}>
            {menus.map((menu) => (
              <button key={menu.id} className={`${styles.menuItem} ${selectedMenu?.id === menu.id ? styles.menuSelected : ""}`} onClick={() => onSelectMenu(menu)}>
                <span className={styles.menuDot} /><span>{menu.name}{!menu.is_active && <small> غير منشورة</small>}</span><ArrowUpRight size={15} />
              </button>
            ))}
          </div>
        </>}
        {section === "hours" && selectedBranch && (
          <BranchSettings branch={selectedBranch} busy={busy} onSave={onUpdateBranch} />
        )}
      </section>

      <section className={styles.panel}>
        {section === "catalog" ? (
          selectedMenu && catalog ? (
            <>
              <div className={styles.panelHeader}>
                <div><span className={styles.panelEyebrow}>{selectedBranch?.name} · {catalog.name}</span><h2>تصنيفات وأصناف القائمة</h2></div>
                <button className={styles.smallAction} disabled={busy} onClick={() => onToggleActive("menu", catalog.id, !catalog.is_active)}>{catalog.is_active ? "إيقاف القائمة" : "نشر القائمة"}</button>
              </div>
              <details className={styles.editDetails}>
                <summary>تعديل القائمة</summary>
                <form className={styles.editForm} onSubmit={(event) => {
                  event.preventDefault();
                  const data = new FormData(event.currentTarget);
                  onUpdateMenu(catalog.id, {
                    name: String(data.get("name") ?? ""),
                    description: String(data.get("description") ?? ""),
                  });
                }}>
                  <input name="name" defaultValue={catalog.name} required maxLength={120} aria-label="اسم القائمة" />
                  <input name="description" defaultValue={catalog.description ?? ""} maxLength={512} aria-label="وصف القائمة" />
                  <button className={styles.smallAction} type="submit" disabled={busy}>حفظ</button>
                </form>
              </details>
              <form className={styles.inlineForm} onSubmit={(event) => {
                event.preventDefault();
                const data = new FormData(event.currentTarget);
                onCreateCategory({ name: String(data.get("name") ?? ""), description: String(data.get("description") ?? "") || null });
                event.currentTarget.reset();
              }}>
                <input name="name" placeholder="اسم التصنيف" required maxLength={120} />
                <input name="description" placeholder="وصف (اختياري)" maxLength={512} />
                <button className={styles.iconButton} type="submit" disabled={busy} aria-label="إضافة تصنيف"><Plus size={19} /></button>
              </form>
              <div className={styles.catalogList}>
                {catalog.categories.map((category) => (
                  <article className={styles.categoryCard} key={category.id}>
                    <div className={styles.categoryHeading}>
                      <div><h3>{category.name}</h3><span>{category.items.length} أصناف</span></div>
                      <button className={styles.smallAction} disabled={busy} onClick={() => onToggleActive("category", category.id, !category.is_active)}>{category.is_active ? "إيقاف التصنيف" : "إعادة النشر"}</button>
                    </div>
                    <details className={styles.editDetails}>
                      <summary>تعديل التصنيف</summary>
                      <form className={styles.editForm} onSubmit={(event) => {
                        event.preventDefault();
                        const data = new FormData(event.currentTarget);
                        onUpdateCategory(category.id, {
                          name: String(data.get("name") ?? ""),
                          description: String(data.get("description") ?? ""),
                        });
                      }}>
                        <input name="name" defaultValue={category.name} required maxLength={120} aria-label="اسم التصنيف" />
                        <input name="description" defaultValue={category.description ?? ""} maxLength={512} aria-label="وصف التصنيف" />
                        <button className={styles.smallAction} type="submit" disabled={busy}>حفظ</button>
                      </form>
                    </details>
                    <form className={styles.itemCreateForm} onSubmit={(event) => {
                      event.preventDefault();
                      const data = new FormData(event.currentTarget);
                      onCreateItem(category.id, {
                        name: String(data.get("name") ?? ""),
                        description: String(data.get("description") ?? "") || null,
                      });
                      event.currentTarget.reset();
                    }}>
                      <input name="name" placeholder="اسم الصنف الجديد" required maxLength={160} />
                      <input name="description" placeholder="وصف الصنف" maxLength={4000} />
                      <button className={styles.iconButton} type="submit" disabled={busy} aria-label="إضافة صنف"><Plus size={18} /></button>
                    </form>
                    {category.items.map((item) => (
                      <ItemEditor
                        key={`${item.id}-${item.branch_item?.price ?? "unset"}-${item.branch_item?.is_available ?? false}`}
                        item={item}
                        busy={busy}
                        onSave={(body) => onSavePrice(item.id, body)}
                        onUpdate={(body) => onUpdateItem(item.id, body)}
                        onToggleActive={(active) => onToggleActive("item", item.id, active)}
                      />
                    ))}
                  </article>
                ))}
                {catalog.categories.length === 0 && <div className={styles.emptyState}><Utensils size={24} /><strong>ابدأ بتصنيف</strong><span>أضف تصنيفاً ثم أدرج أصنافه وأسعارها.</span></div>}
              </div>
            </>
          ) : <div className={styles.emptyState}><Utensils size={25} /><strong>اختر قائمة لإدارتها</strong><span>حدّد العلامة والفرع ثم اختر قائمة أو أنشئ واحدة.</span></div>
        ) : selectedBranch ? (
          <>
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>{selectedBranch.name} · {selectedBranch.timezone_name}</span><h2>أوقات الدوام</h2></div></div>
            <form className={styles.hoursForm} onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              onCreateHour({
                day_of_week: Number(data.get("day_of_week")),
                opens_at: String(data.get("opens_at") ?? ""),
                closes_at: String(data.get("closes_at") ?? ""),
              });
              event.currentTarget.reset();
            }}>
              <select name="day_of_week" aria-label="اليوم">{weekdays.map((day, index) => <option key={day} value={index}>{day}</option>)}</select>
              <input name="opens_at" type="time" required aria-label="وقت الفتح" />
              <span>إلى</span>
              <input name="closes_at" type="time" required aria-label="وقت الإغلاق" />
              <button className={styles.iconButton} type="submit" disabled={busy} aria-label="إضافة وقت"><Plus size={18} /></button>
            </form>
            <div className={styles.hoursList}>
              {weekdays.map((day, index) => {
                const dayHours = hours.filter((hour) => hour.day_of_week === index);
                return (
                  <div className={styles.dayRow} key={day}>
                    <strong>{day}</strong>
                    <div className={styles.timeIntervals}>
                      {dayHours.length === 0 ? <span className={styles.closed}>مغلق</span> : dayHours.map((hour) => (
                        <span className={styles.hourControls} key={hour.id}>
                          <button className={`${styles.timeChip} ${!hour.is_active ? styles.timeInactive : ""}`} disabled={busy} onClick={() => onToggleHour(hour, !hour.is_active)}>
                            {hour.opens_at.slice(0, 5)} – {hour.closes_at.slice(0, 5)}
                            <span>{hour.is_active ? "مفعّل" : "متوقف"}</span>
                          </button>
                          <small className={styles.hourVerification}>
                            {hour.verification_status === "confirmed" ? "مؤكد" : hour.verification_status === "rejected" ? "مرفوض" : "مقترح"}
                          </small>
                          {hour.verification_status !== "confirmed" && (
                            <button className={styles.hourReviewButton} type="button" disabled={busy} onClick={() => onVerifyHour(hour, "confirmed")}>
                              تأكيد
                            </button>
                          )}
                          {hour.verification_status === "proposed" && (
                            <button className={styles.hourReviewButton} type="button" disabled={busy} onClick={() => onVerifyHour(hour, "rejected")}>
                              رفض
                            </button>
                          )}
                        </span>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
            <div className={styles.infoBanner}><Clock3 size={17} /> الساعات الجديدة مقترحة افتراضياً ولا تُعرض للعموم حتى تأكيدها. اضغط على الفترة لتفعيلها أو إيقافها؛ يدعم الفرع أكثر من فترة يومياً وعبر منتصف الليل.</div>
          </>
        ) : <div className={styles.emptyState}><Clock3 size={25} /><strong>اختر فرعاً أولاً</strong><span>تُدار ساعات العمل والمنطقة الزمنية لكل فرع بشكل مستقل.</span></div>}
      </section>

      {section === "hours" && (
        <HourExceptionsSection
          branches={branches}
          selectedBranch={selectedBranch}
          exceptions={hourExceptions}
          busy={busy}
          onSelectBranch={onSelectExceptionBranch}
          onCreate={onCreateHourException}
          onUpdate={onUpdateHourException}
        />
      )}
    </div>
  );
}

type EditableItem = MenuCatalog["categories"][number]["items"][number];

function ItemEditor({
  item,
  busy,
  onSave,
  onUpdate,
  onToggleActive,
}: {
  item: EditableItem;
  busy: boolean;
  onSave: (body: unknown) => void;
  onUpdate: (body: unknown) => void;
  onToggleActive: (active: boolean) => void;
}) {
  const [price, setPrice] = useState(item.branch_item?.price ?? "");
  const [available, setAvailable] = useState(item.branch_item?.is_available ?? false);
  return (
    <div className={styles.itemRow}>
      <div className={styles.itemIdentity}>
        <strong>{item.name}</strong>
        <span>{item.description || "بدون وصف"}{!item.is_active ? " · غير منشور" : ""}</span>
        <details className={styles.editDetails}>
          <summary>تعديل الصنف</summary>
          <form className={styles.editForm} onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            onUpdate({
              name: String(data.get("name") ?? ""),
              description: String(data.get("description") ?? ""),
            });
          }}>
            <input name="name" defaultValue={item.name} required maxLength={160} aria-label="اسم الصنف" />
            <input name="description" defaultValue={item.description ?? ""} maxLength={4000} aria-label="وصف الصنف" />
            <button className={styles.smallAction} type="submit" disabled={busy}>حفظ</button>
          </form>
        </details>
      </div>
      <form className={styles.priceForm} onSubmit={(event) => {
        event.preventDefault();
        onSave({ price: Number(price), currency: "JOD", is_available: available });
      }}>
        <label className={styles.priceInput}><span>السعر · د.أ</span><input value={price} onChange={(event) => setPrice(event.target.value)} type="number" step="0.001" min="0.001" required /></label>
        <label className={styles.availabilityToggle}><input type="checkbox" checked={available} onChange={(event) => setAvailable(event.target.checked)} /><span>متوفر</span></label>
        <button className={styles.savePrice} type="submit" disabled={busy || !price}>حفظ</button>
        <button className={styles.smallAction} type="button" disabled={busy} onClick={() => onToggleActive(!item.is_active)}>{item.is_active ? "إيقاف" : "نشر"}</button>
      </form>
    </div>
  );
}

function BranchSettings({
  branch,
  busy,
  onSave,
}: {
  branch: Branch;
  busy: boolean;
  onSave: (body: Record<string, unknown>) => void;
}) {
  return (
    <div className={styles.branchSettings}>
      <div className={styles.divider} />
      <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>إعدادات الفرع</span><h2>بيانات الموقع والوقت</h2></div></div>
      <form className={styles.formStack} onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const latitude = String(data.get("latitude") ?? "").trim();
        const longitude = String(data.get("longitude") ?? "").trim();
        onSave({
          name: String(data.get("name") ?? ""),
          address: String(data.get("address") ?? ""),
          timezone_name: String(data.get("timezone_name") ?? ""),
          ...(latitude && longitude ? { latitude: Number(latitude), longitude: Number(longitude) } : {}),
        });
      }}>
        <label>اسم الفرع<input name="name" defaultValue={branch.name} required maxLength={160} /></label>
        <label>العنوان<input name="address" defaultValue={branch.address ?? ""} maxLength={512} /></label>
        <label>المنطقة الزمنية<input name="timezone_name" defaultValue={branch.timezone_name} required maxLength={64} /></label>
        <div className={styles.formRow}><label>خط العرض<input name="latitude" type="number" step="any" min="-90" max="90" defaultValue={branch.latitude ?? ""} /></label><label>خط الطول<input name="longitude" type="number" step="any" min="-180" max="180" defaultValue={branch.longitude ?? ""} /></label></div>
        <button className={styles.secondaryButton} type="submit" disabled={busy}><Check size={16} /> حفظ بيانات الفرع</button>
      </form>
      <div className={styles.infoBanner}><MapPin size={17} /> الموقع مطلوب لاعتماد الفرع وظهوره في البحث القريب.</div>
    </div>
  );
}

type StaffSectionProps = {
  brands: Brand[];
  selectedBrand: Brand | null;
  branches: Branch[];
  selectedBranch: Branch | null;
  roles: StoreRole[];
  members: StoreStaffMember[];
  invitations: StoreInvitation[];
  issuedInvitation: IssuedInvitation | null;
  busy: boolean;
  onSelectBrand: (brand: Brand) => void;
  onSelectBranch: (branch: Branch) => void;
  onInvite: (phone: string, roleId: string) => void;
  onUpdateMembership: (
    member: StoreStaffMember,
    update: { status?: "active" | "suspended"; store_role_id?: string },
  ) => void;
  onCancelInvitation: (invitation: StoreInvitation) => void;
};

function StaffSection({
  brands,
  selectedBrand,
  branches,
  selectedBranch,
  roles,
  members,
  invitations,
  issuedInvitation,
  busy,
  onSelectBrand,
  onSelectBranch,
  onInvite,
  onUpdateMembership,
  onCancelInvitation,
}: StaffSectionProps) {
  return (
    <div className={styles.managementLayout}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div><span className={styles.panelEyebrow}>تحديد النطاق</span><h2>العلامة والفرع</h2></div>
        </div>
        <label className={styles.selectLabel}>العلامة التجارية
          <select value={selectedBrand?.id ?? ""} onChange={(event) => {
            const brand = brands.find((item) => item.id === event.target.value);
            if (brand) onSelectBrand(brand);
          }}>
            <option value="">اختر العلامة</option>
            {brands.map((brand) => <option key={brand.id} value={brand.id}>{brand.name}</option>)}
          </select>
        </label>
        <label className={styles.selectLabel}>الفرع
          <select value={selectedBranch?.id ?? ""} onChange={(event) => {
            const branch = branches.find((item) => item.id === event.target.value);
            if (branch) onSelectBranch(branch);
          }}>
            <option value="">اختر الفرع</option>
            {branches.map((branch) => <option key={branch.id} value={branch.id}>{branch.name}</option>)}
          </select>
        </label>
        {selectedBranch && (
          <>
            <div className={styles.divider} />
            <div className={styles.panelHeader}>
              <div><span className={styles.panelEyebrow}>دعوة إلى {selectedBranch.name}</span><h2>إضافة موظف</h2></div>
            </div>
            <form className={styles.formStack} onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              onInvite(String(data.get("phone") ?? ""), String(data.get("store_role_id") ?? ""));
              event.currentTarget.reset();
            }}>
              <label>رقم الهاتف
                <input name="phone" type="tel" placeholder="+962…" required minLength={8} maxLength={24} />
              </label>
              <label>الدور
                <select name="store_role_id" required disabled={roles.length === 0}>
                  {roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                </select>
              </label>
              <button className={styles.secondaryButton} type="submit" disabled={busy || roles.length === 0}>
                <Plus size={16} /> إنشاء دعوة
              </button>
            </form>
            <div className={styles.infoBanner}>
              لا تُرسل الدعوة عبر SMS تلقائياً؛ سلّم رمزها للموظف عبر قناة معتمدة.
            </div>
            {issuedInvitation && (
              <div className={styles.noticeBanner}>
                <span>رمز دعوة {issuedInvitation.phone_e164} · ينتهي {new Date(issuedInvitation.expires_at).toLocaleString("ar-JO")}</span>
                <code dir="ltr">{issuedInvitation.token}</code>
              </div>
            )}
          </>
        )}
      </section>

      <section className={styles.panel}>
        {!selectedBranch ? (
          <div className={styles.emptyState}><Users size={24} /><strong>اختر فرعاً أولاً</strong><span>تُدار عضويات الموظفين والدعوات لكل متجر على حدة.</span></div>
        ) : (
          <>
            <div className={styles.panelHeader}>
              <div><span className={styles.panelEyebrow}>{selectedBranch.name}</span><h2>الموظفون</h2></div>
            </div>
            <div className={styles.catalogList}>
              {members.map((member) => (
                <article className={styles.categoryCard} key={member.id}>
                  <div className={styles.categoryHeading}>
                    <div><h3 dir="ltr">{member.phone_e164}</h3><span>{member.store_role_name} · {member.status === "active" ? "نشط" : member.status === "suspended" ? "موقوف" : "ملغى"}</span></div>
                    <button
                      className={styles.smallAction}
                      disabled={busy || member.status === "revoked"}
                      onClick={() => onUpdateMembership(member, { status: member.status === "active" ? "suspended" : "active" })}
                    >
                      {member.status === "active" ? "إيقاف العضوية" : member.status === "suspended" ? "إعادة التفعيل" : "ملغى"}
                    </button>
                  </div>
                  <label className={styles.selectLabel}>تغيير الدور
                    <select
                      value={member.store_role_id}
                      disabled={busy}
                      onChange={(event) => onUpdateMembership(member, { store_role_id: event.target.value })}
                    >
                      {!roles.some((role) => role.id === member.store_role_id) && (
                        <option value={member.store_role_id}>{member.store_role_name} (غير مفعّل)</option>
                      )}
                      {roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                    </select>
                  </label>
                </article>
              ))}
              {members.length === 0 && <div className={styles.emptyState}><Users size={24} /><strong>لا يوجد موظفون مسجلون</strong><span>أنشئ دعوة للبدء؛ ستظهر العضوية بعد قبولها والتحقق من الهاتف.</span></div>}
            </div>
            <div className={styles.divider} />
            <div className={styles.panelHeader}><div><span className={styles.panelEyebrow}>الحالة</span><h2>الدعوات</h2></div></div>
            <div className={styles.catalogList}>
              {invitations.map((invitation) => {
                const pending = !invitation.accepted_at && !invitation.cancelled_at && !invitation.is_expired;
                const status = invitation.accepted_at
                  ? "مقبولة"
                  : invitation.cancelled_at
                    ? "ملغاة"
                    : pending
                      ? "بانتظار القبول"
                      : "منتهية";
                return (
                  <article className={styles.categoryCard} key={invitation.id}>
                    <div className={styles.categoryHeading}>
                      <div><h3 dir="ltr">{invitation.phone_e164}</h3><span>{status} · تنتهي {new Date(invitation.expires_at).toLocaleDateString("ar-JO")}</span></div>
                      {pending && <button className={styles.smallAction} disabled={busy} onClick={() => onCancelInvitation(invitation)}>إلغاء الدعوة</button>}
                    </div>
                  </article>
                );
              })}
              {invitations.length === 0 && <div className={styles.emptyState}><span>لا توجد دعوات لهذا الفرع.</span></div>}
            </div>
          </>
        )}
      </section>
    </div>
  );
}

function SourceReviewSection({
  batches,
  selectedBatchId,
  restaurants,
  selectedRestaurant,
  menus,
  items,
  busy,
  onSelectBatch,
  onSelectRestaurant,
  onLoadMore,
  onRefresh,
}: {
  batches: SourceImportBatch[];
  selectedBatchId: string | null;
  restaurants: SourceRestaurant[];
  selectedRestaurant: SourceRestaurant | null;
  menus: SourceMenu[];
  items: SourceCatalogItem[];
  busy: boolean;
  onSelectBatch: (batchId: string) => void;
  onSelectRestaurant: (restaurant: SourceRestaurant) => void;
  onLoadMore: () => void;
  onRefresh: () => void;
}) {
  const selectedBatch = batches.find((batch) => batch.id === selectedBatchId) ?? null;
  return (
    <div className={styles.sourceReview}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div>
            <span className={styles.panelEyebrow}>بيانات محفوظة للمراجعة</span>
            <h2>دفعات المصدر</h2>
          </div>
          <button className={styles.secondaryButton} type="button" disabled={busy} onClick={onRefresh}>تحديث</button>
        </div>
        <div className={styles.infoBanner}>
          <CircleAlert size={17} />
          السجلات المعروضة غير منشورة ولا تمثل فروعاً فعلية. لا يمكن إتاحتها للبحث قبل استكمال بيانات الفرع ومراجعته واعتماده.
        </div>
        {batches.length === 0 ? (
          <div className={styles.emptyState}><FileSearch size={24} /><strong>لا توجد دفعات مستوردة</strong><span>شغّل أداة الاستيراد بوضع dry-run للمراجعة أو apply لتخزين نسخة المصدر في مساحة المراجعة فقط.</span></div>
        ) : (
          <div className={styles.sourceBatchList}>
            {batches.map((batch) => (
              <button
                type="button"
                key={batch.id}
                className={`${styles.sourceBatch} ${selectedBatchId === batch.id ? styles.sourceBatchSelected : ""}`}
                disabled={busy}
                onClick={() => onSelectBatch(batch.id)}
              >
                <strong>{batch.source_path}</strong>
                <span>{batch.restaurant_count} مطعماً · {batch.menu_count} قائمة مصدر · {batch.item_count} صنفاً</span>
                <small>نسخة المصدر: {batch.source_sha256.slice(0, 12)} · المحلل {batch.parser_version}</small>
              </button>
            ))}
          </div>
        )}
      </section>

      {selectedBatch && (
        <section className={styles.sourceReviewDetails}>
          <section className={styles.panel}>
            <div className={styles.panelHeader}>
              <div><span className={styles.panelEyebrow}>لا توجد فروع فعلية في هذا المصدر</span><h2>مطاعم المصدر</h2></div>
              <span className={styles.countBadge}>{restaurants.length} مطعماً</span>
            </div>
            <div className={styles.sourceRestaurantList}>
              {restaurants.map((restaurant) => (
                <button
                  type="button"
                  key={restaurant.id}
                  className={`${styles.sourceRestaurant} ${selectedRestaurant?.id === restaurant.id ? styles.sourceRestaurantSelected : ""}`}
                  disabled={busy}
                  onClick={() => onSelectRestaurant(restaurant)}
                >
                  <strong>{restaurant.source_name}</strong>
                  <span>{restaurant.item_count} صنفاً · سطر {restaurant.source_line}</span>
                  <small>
                    {restaurant.items_missing_price_count > 0
                      ? `${restaurant.items_missing_price_count} سعر يحتاج مراجعة`
                      : "الأسعار قابلة للمراجعة"}
                    {restaurant.hours_proposal_status === "proposed" ? " · ساعات مقترحة فقط" : ""}
                  </small>
                  {restaurant.review_flags.length > 0 && (
                    <small>{restaurant.review_flags.map((flag) => sourceReviewFlagLabels[flag] ?? flag).join(" · ")}</small>
                  )}
                </button>
              ))}
              {restaurants.length === 0 && <div className={styles.emptyState}><strong>لا توجد سجلات مطاعم في هذه الدفعة</strong></div>}
            </div>
          </section>

          <section className={styles.panel}>
            {!selectedRestaurant ? (
              <div className={styles.emptyState}><Utensils size={24} /><strong>اختر مطعماً للمراجعة</strong><span>ستظهر الأصناف مع الأسعار وأسطر المصدر دون نشرها في الكتالوج العام.</span></div>
            ) : (
              <>
                <div className={styles.panelHeader}>
                  <div>
                    <span className={styles.panelEyebrow}>سطر المصدر {selectedRestaurant.source_line} · {selectedRestaurant.review_status}</span>
                    <h2>{selectedRestaurant.source_name}</h2>
                  </div>
                  <span className={styles.countBadge}>{selectedRestaurant.item_count} صنفاً</span>
                </div>
                {selectedRestaurant.hours_proposal && (
                  <>
                    <div className={styles.infoBanner}>
                      <Clock3 size={17} />
                      ساعات افتراضية مقترحة وغير مؤكدة ({selectedRestaurant.hours_proposal_type}); لا تعني موافقة المطعم ولا تفعّل استقبال الطلبات.
                    </div>
                    <div className={styles.proposedHours}>
                      {selectedRestaurant.hours_proposal.map((hour) => (
                        <span key={hour.day_of_week}>
                          {weekdays[hour.day_of_week]}: {hour.opens_at}–{hour.closes_at}{hour.overnight ? " (اليوم التالي)" : ""}
                        </span>
                      ))}
                    </div>
                  </>
                )}
                <div className={styles.sourceMenuList}>
                  <strong>قوائم المصدر</strong>
                  {menus.map((menu) => (
                    <span key={menu.id}>{menu.source_name} · سطر {menu.source_line} · غير معتمدة</span>
                  ))}
                  {menus.length === 0 && <span>لا توجد عناوين قوائم منفصلة لهذا المطعم في المصدر.</span>}
                </div>
                <div className={styles.sourceItemList}>
                  {items.map((item) => (
                    <article className={styles.sourceItem} key={item.id}>
                      <div className={styles.sourceItemHeading}>
                        <strong>{item.source_label || "اسم غير محدد في المصدر"}</strong>
                        <span>سطر {item.source_line}{item.source_end_line !== item.source_line ? `–${item.source_end_line}` : ""}</span>
                      </div>
                      <p>{item.source_body || "لا يوجد وصف إضافي."}</p>
                      <div className={styles.sourceItemMeta}>
                        <span>
                          {item.price_parse_status === "parsed" && item.price_amount
                            ? `${item.price_amount} ${item.currency}`
                            : "السعر يحتاج مراجعة"}
                        </span>
                        <span>{item.review_status === "needs_review" ? "غير معتمد" : "بيانات ناقصة"}</span>
                        {item.review_flags.map((flag) => <span key={flag}>{flag}</span>)}
                      </div>
                      <details className={styles.sourceRaw}>
                        <summary>عرض النص الأصلي</summary>
                        <pre>{item.source_raw}</pre>
                      </details>
                    </article>
                  ))}
                  {items.length === 0 && <div className={styles.emptyState}><strong>لا توجد أصناف مسجلة</strong></div>}
                </div>
                {items.length < selectedRestaurant.item_count && (
                  <button className={styles.secondaryButton} type="button" disabled={busy} onClick={onLoadMore}>تحميل المزيد</button>
                )}
              </>
            )}
          </section>
        </section>
      )}
    </div>
  );
}

type ZonesSectionProps = {
  branches: Branch[];
  selectedBranch: Branch | null;
  zones: DeliveryZone[];
  zonesBranchId: string | null;
  busy: boolean;
  onSelectBranch: (branch: Branch) => void;
  onCreateZone: (body: {
    name: string;
    boundary: { type: string; coordinates: unknown };
    fee_multiplier?: string;
    min_fee?: string | null;
    max_fee?: string | null;
    is_active?: boolean;
  }) => Promise<unknown>;
  onToggleZone: (zone: DeliveryZone, isActive: boolean) => Promise<void>;
};

function ZonesSection(props: ZonesSectionProps) {
  const {
    branches, selectedBranch, zones, zonesBranchId, busy,
    onSelectBranch, onCreateZone, onToggleZone,
  } = props;
  const [createName, setCreateName] = useState("");
  const [createBoundary, setCreateBoundary] = useState<{ type: string; coordinates: unknown } | null>(null);
  const [createFeeMultiplier, setCreateFeeMultiplier] = useState("1");
  const [createMinFee, setCreateMinFee] = useState("");
  const [createMaxFee, setCreateMaxFee] = useState("");
  const [createError, setCreateError] = useState("");

  const activeZones = zones.filter((z) => z.is_active);
  const inactiveZones = zones.filter((z) => !z.is_active);

  return (
    <div className={styles.pageGrid}>
      <section className={styles.panel}>
        <div className={styles.panelHeader}>
          <div>
            <span className={styles.panelEyebrow}>مناطق التوصيل</span>
            <h2>مناطق التوصيل حسب الفرع</h2>
          </div>
          {zonesBranchId ? <span className={styles.countBadge}>{zones.length} منطقة</span> : null}
        </div>

        <label className={styles.selectLabel}>اختر الفرع</label>
        <select value={selectedBranch?.id ?? ""} onChange={(event) => {
          const branch = branches.find((b) => b.id === event.target.value);
          if (branch) onSelectBranch(branch);
        }} disabled={busy}>
          <option value="">— اختر فرعًا —</option>
          {branches.map((branch) => (
            <option key={branch.id} value={branch.id}>{branch.name}</option>
          ))}
        </select>

        {!selectedBranch ? (
          <div className={styles.emptyState}><MapPin size={24} /><strong>اختر فرعًا لعرض مناطق التوصيل الخاصة به.</strong></div>
        ) : (
          <>
            <div className={styles.divider} />
            <div className={styles.panelHeader}>
              <div>
                <span className={styles.panelEyebrow}>قائمة المناطق</span>
                <h2>{selectedBranch.name}</h2>
              </div>
            </div>
            <div className={styles.listStack}>
              {zones.length === 0 ? (
                <div className={styles.emptyState}><MapPin size={24} /><strong>لا توجد مناطق مسجلة لهذا الفرع.</strong></div>
              ) : (
                <>
                  <div className={styles.zoneGroup}>
                    <strong>نشطة</strong>
                    {activeZones.map((zone) => (
                      <article key={zone.id} className={styles.zoneCard}>
                        <span className={styles.zoneName}>{zone.name}</span>
                        <span className={styles.zoneFee}>عامل السعر: {zone.fee_multiplier}</span>
                        <button className={styles.smallAction} onClick={() => void onToggleZone(zone, false)}>تعطيل</button>
                      </article>
                    ))}
                  </div>
                  <div className={styles.zoneGroup}>
                    <strong>معطلة</strong>
                    {inactiveZones.map((zone) => (
                      <article key={zone.id} className={styles.zoneCard}>
                        <span className={styles.zoneName}>{zone.name}</span>
                        <span className={styles.zoneFee}>عامل السعر: {zone.fee_multiplier}</span>
                        <button className={styles.smallAction} onClick={() => void onToggleZone(zone, true)}>تفعيل</button>
                      </article>
                    ))}
                  </div>
                </>
              )}
            </div>

            <div className={styles.divider} />
            <div className={styles.panelHeader}>
              <div>
                <span className={styles.panelEyebrow}>منطقة جديدة</span>
                <h2>إضافة منطقة توصيل</h2>
              </div>
            </div>
            {createError && <div className={styles.errorBanner} style={{ position: "static" }}>{createError}</div>}
            <form className={styles.formStack} onSubmit={(event) => {
              event.preventDefault();
              setCreateError("");
              if (!createName.trim()) { setCreateError("اسم المنطقة مطلوب."); return; }
              if (!createBoundary) { setCreateError("يجب تحديد حدود المنطقة (قائمة مضلعة)."); return; }
              const feeMultiplier = createFeeMultiplier ? parseFloat(createFeeMultiplier) : 1;
              if (!Number.isFinite(feeMultiplier) || feeMultiplier <= 0) { setCreateError("عامل السعر يجب أن يكون رقمًا أكبر من صفر."); return; }
              void onCreateZone({
                name: createName.trim(),
                boundary: createBoundary,
                fee_multiplier: createFeeMultiplier || undefined,
                min_fee: createMinFee.trim() || undefined,
                max_fee: createMaxFee.trim() || undefined,
                is_active: true,
              }).then(() => {
                setCreateName("");
                setCreateBoundary(null);
                setCreateFeeMultiplier("1");
                setCreateMinFee("");
                setCreateMaxFee("");
              }).catch((error) => {
                setCreateError(error instanceof ApiError ? error.message : "فشل إنشاء المنطقة.");
              });
            }}>
              <div className={styles.formRow}>
                <label>اسم المنطقة<input name="zone_name" required maxLength={120} value={createName} onChange={(event) => setCreateName(event.target.value)} /></label>
                <label>عامل السعر<input name="fee_multiplier" type="number" step="0.001" min="0" value={createFeeMultiplier} onChange={(event) => setCreateFeeMultiplier(event.target.value)} /></label>
              </div>
              <div className={styles.formRow}>
                <label>الحد الأدنى للسعر (اختياري)<input name="min_fee" type="number" step="0.001" min="0" value={createMinFee} onChange={(event) => setCreateMinFee(event.target.value)} /></label>
                <label>الحد الأقصى للسعر (اختياري)<input name="max_fee" type="number" step="0.001" min="0" value={createMaxFee} onChange={(event) => setCreateMaxFee(event.target.value)} /></label>
              </div>
              <div className={styles.formRow}>
                <label>حدود المنطقة (GeoJSON Polygon)<textarea name="boundary" required placeholder='{"type":"Polygon","coordinates":[[[...]]]}' value={createBoundary ? JSON.stringify(createBoundary) : ""} onChange={(event) => {
                  try { setCreateBoundary(JSON.parse(event.target.value)); } catch { setCreateBoundary(null); }
                }} /></label>
              </div>
              <small className={styles.cardText}>يجب أن يكون الحد ممثلاً ككائن GeoJSON من نوع Polygon أو MultiPolygon.</small>
              <button className={styles.primaryButton} type="submit" disabled={busy || !createName.trim() || !createBoundary}>إنشاء المنطقة</button>
            </form>
          </>
        )}
      </section>
    </div>
  );
}
