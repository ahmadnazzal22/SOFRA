"use client";

import type { ReactNode } from "react";

import { AuthProvider } from "./auth-provider";
import { LocaleProvider } from "./locale-provider";
import { StoreProvider } from "./store-provider";
import { ToastProvider } from "./toast-provider";

export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <LocaleProvider>
      <ToastProvider>
        <AuthProvider>
          <StoreProvider>{children}</StoreProvider>
        </AuthProvider>
      </ToastProvider>
    </LocaleProvider>
  );
}
