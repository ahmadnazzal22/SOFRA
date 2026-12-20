/** The approved 10-key store permission matrix (single source of truth). */

export const PERMISSIONS = {
  ordersRead: "orders.read",
  ordersManage: "orders.manage",
  menuRead: "menu.read",
  menuManage: "menu.manage",
  storeProfileRead: "store.profile.read",
  storeProfileManage: "store.profile.manage",
  staffRead: "staff.read",
  reportsRead: "reports.read",
  storeSettingsManage: "store.settings.manage",
  membershipsManage: "memberships.manage",
} as const;

export type PermissionKey = (typeof PERMISSIONS)[keyof typeof PERMISSIONS];

export const ALL_PERMISSION_KEYS: PermissionKey[] = Object.values(PERMISSIONS);

export function hasPermission(
  permissions: readonly string[] | undefined | null,
  key: PermissionKey,
): boolean {
  return Boolean(permissions?.includes(key));
}

export function hasAnyPermission(
  permissions: readonly string[] | undefined | null,
  keys: readonly PermissionKey[],
): boolean {
  return keys.some((key) => hasPermission(permissions, key));
}

/** Role key → the approved permission set, for display purposes only. */
export const ROLE_LABELS: Record<string, { ar: string; en: string }> = {
  owner: { ar: "المالك", en: "Owner" },
  manager: { ar: "مدير", en: "Manager" },
  order_staff: { ar: "موظف طلبات", en: "Order staff" },
  menu_staff: { ar: "موظف قائمة", en: "Menu staff" },
};
