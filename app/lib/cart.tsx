"use client";

import { useSyncExternalStore } from "react";
import type { DeliveryLocation } from "./types";

export type CartLine = {
  branchId: string;
  branchName: string;
  branchAddress: string | null;
  itemId: string;
  itemName: string;
  price: string;
  currency: string;
  quantity: number;
  isTestData: boolean;
};

export type AddResult =
  | { ok: true }
  | { ok: false; reason: "branch" | "currency" | "unavailable" };

type Snapshot = {
  lines: CartLine[];
  location: DeliveryLocation | null;
};

const CART_KEY = "sofra.cart.v1";
const LOCATION_KEY = "sofra.delivery-location";

const EMPTY: Snapshot = { lines: [], location: null };

let snapshot: Snapshot | null = null;
const listeners = new Set<() => void>();

function isLine(value: unknown): value is CartLine {
  if (typeof value !== "object" || value === null) return false;
  const line = value as Record<string, unknown>;
  return (
    typeof line.branchId === "string" &&
    typeof line.branchName === "string" &&
    typeof line.itemId === "string" &&
    typeof line.itemName === "string" &&
    typeof line.price === "string" &&
    typeof line.currency === "string" &&
    typeof line.quantity === "number" &&
    Number.isFinite(line.quantity) &&
    line.quantity > 0 &&
    typeof line.isTestData === "boolean"
  );
}

function readCart(raw: string | null): CartLine[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const lines = parsed.filter(isLine);
    if (lines.length === 0) return [];
    // A persisted cart always belongs to a single branch.
    const branch = lines[0].branchId;
    return lines.filter((line) => line.branchId === branch);
  } catch {
    return [];
  }
}

function readLocation(raw: string | null): DeliveryLocation | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Record<string, unknown>;
    if (
      typeof value.latitude !== "number" ||
      typeof value.longitude !== "number" ||
      typeof value.label !== "string" ||
      value.latitude < -90 ||
      value.latitude > 90 ||
      value.longitude < -180 ||
      value.longitude > 180
    ) {
      return null;
    }
    return {
      latitude: value.latitude,
      longitude: value.longitude,
      label: value.label,
    };
  } catch {
    return null;
  }
}

function load(): Snapshot {
  try {
    return {
      lines: readCart(window.localStorage.getItem(CART_KEY)),
      location: readLocation(window.localStorage.getItem(LOCATION_KEY)),
    };
  } catch {
    return EMPTY;
  }
}

function persist(next: Snapshot) {
  try {
    if (next.lines.length === 0) window.localStorage.removeItem(CART_KEY);
    else window.localStorage.setItem(CART_KEY, JSON.stringify(next.lines));
    if (next.location === null) window.localStorage.removeItem(LOCATION_KEY);
    else
      window.localStorage.setItem(
        LOCATION_KEY,
        JSON.stringify(next.location),
      );
  } catch {
    // Storage can be blocked or full; the cart still works for this session.
  }
}

function getSnapshot(): Snapshot {
  if (snapshot === null) snapshot = load();
  return snapshot;
}

function getServerSnapshot(): Snapshot {
  return EMPTY;
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function commit(next: Snapshot) {
  snapshot = next;
  persist(next);
  listeners.forEach((listener) => listener());
}

export function addToCart(
  line: Omit<CartLine, "quantity">,
  quantity = 1,
): AddResult {
  if (quantity < 1) return { ok: false, reason: "unavailable" };
  const current = getSnapshot();
  if (current.lines.length > 0) {
    if (current.lines[0].branchId !== line.branchId) {
      return { ok: false, reason: "branch" };
    }
    if (current.lines[0].currency !== line.currency) {
      return { ok: false, reason: "currency" };
    }
  }
  const existing = current.lines.find((row) => row.itemId === line.itemId);
  commit({
    ...current,
    lines: existing
      ? current.lines.map((row) =>
          row.itemId === line.itemId
            ? { ...row, quantity: row.quantity + quantity }
            : row,
        )
      : [...current.lines, { ...line, quantity }],
  });
  return { ok: true };
}

function setLines(update: (lines: CartLine[]) => CartLine[]) {
  const current = getSnapshot();
  commit({ ...current, lines: update(current.lines) });
}

export function setLineQuantity(itemId: string, quantity: number) {
  setLines((lines) =>
    quantity < 1
      ? lines.filter((line) => line.itemId !== itemId)
      : lines.map((line) =>
          line.itemId === itemId ? { ...line, quantity } : line,
        ),
  );
}

export function incrementLine(itemId: string) {
  setLines((lines) =>
    lines.map((line) =>
      line.itemId === itemId
        ? { ...line, quantity: Math.min(line.quantity + 1, 99) }
        : line,
    ),
  );
}

export function decrementLine(itemId: string) {
  setLines((lines) =>
    lines
      .map((line) =>
        line.itemId === itemId ? { ...line, quantity: line.quantity - 1 } : line,
      )
      .filter((line) => line.quantity > 0),
  );
}

export function removeLine(itemId: string) {
  setLines((lines) => lines.filter((line) => line.itemId !== itemId));
}

export function clearCart() {
  const current = getSnapshot();
  commit({ ...current, lines: [] });
}

export function setDeliveryLocation(location: DeliveryLocation) {
  commit({ ...getSnapshot(), location });
}

export function clearDeliveryLocation() {
  commit({ ...getSnapshot(), location: null });
}

export function useCart() {
  const state = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const hydrated = useSyncExternalStore(
    subscribe,
    () => true,
    () => false,
  );

  const count = state.lines.reduce((sum, line) => sum + line.quantity, 0);
  const subtotal = state.lines.reduce(
    (sum, line) => sum + Number(line.price) * line.quantity,
    0,
  );

  return {
    lines: state.lines,
    location: state.location,
    hydrated,
    count,
    subtotal: Number.isFinite(subtotal) ? subtotal : 0,
    currency: state.lines[0]?.currency ?? null,
    branchId: state.lines[0]?.branchId ?? null,
    branchName: state.lines[0]?.branchName ?? null,
    allTestData:
      state.lines.length > 0 && state.lines.every((line) => line.isTestData),
    add: addToCart,
    setQuantity: setLineQuantity,
    increment: incrementLine,
    decrement: decrementLine,
    remove: removeLine,
    clear: clearCart,
    setLocation: setDeliveryLocation,
    clearLocation: clearDeliveryLocation,
  };
}
