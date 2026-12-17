"use client";

import type { ReactNode } from "react";

import { hasAnyPermission, hasPermission, type PermissionKey } from "@/lib/permissions";
import { useStore } from "./store-provider";

export function usePermissions() {
  const { permissions } = useStore();
  return {
    permissions,
    can: (key: PermissionKey) => hasPermission(permissions, key),
    canAny: (keys: PermissionKey[]) => hasAnyPermission(permissions, keys),
  };
}

/** Render `children` only when the caller holds the required permission(s). */
export function PermissionGate({
  permission,
  anyOf,
  children,
  fallback = null,
}: {
  permission?: PermissionKey;
  anyOf?: PermissionKey[];
  children: ReactNode;
  fallback?: ReactNode;
}) {
  const { permissions } = useStore();
  const allowed = permission
    ? hasPermission(permissions, permission)
    : anyOf
      ? hasAnyPermission(permissions, anyOf)
      : false;
  return <>{allowed ? children : fallback}</>;
}
