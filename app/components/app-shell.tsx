"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";

import { PERMISSIONS, type PermissionKey } from "@/lib/permissions";
import { useAuth } from "./auth-provider";
import {
  IconBranch,
  IconClose,
  IconLogout,
  IconMenuBook,
  IconMenuLines,
  IconOverview,
  IconReceipt,
  IconSettings,
  IconStaff,
} from "./icons";
import { LanguageSwitcher } from "./language-switcher";
import { useI18n } from "./locale-provider";
import type { MessageKey } from "@/lib/i18n";
import { usePermissions } from "./permission-gate";
import { useStore } from "./store-provider";
import { StoreSwitcher } from "./store-switcher";
import { Button, Spinner } from "./ui";
import { Wordmark } from "./wordmark";

interface NavItem {
  href: string;
  labelKey: MessageKey;
  icon: (props: { size?: number }) => ReactNode;
  permission?: PermissionKey;
}

const NAV_ITEMS: NavItem[] = [
  { href: "/", labelKey: "nav.overview", icon: IconOverview },
  {
    href: "/branches",
    labelKey: "nav.branches",
    icon: IconBranch,
    permission: PERMISSIONS.storeProfileRead,
  },
  {
    href: "/orders",
    labelKey: "nav.orders",
    icon: IconReceipt,
    permission: PERMISSIONS.ordersRead,
  },
  {
    href: "/menu",
    labelKey: "nav.menu",
    icon: IconMenuBook,
    permission: PERMISSIONS.menuRead,
  },
  {
    href: "/staff",
    labelKey: "nav.staff",
    icon: IconStaff,
    permission: PERMISSIONS.staffRead,
  },
  { href: "/settings", labelKey: "nav.settings", icon: IconSettings },
];

function FullPageSpinner() {
  return (
    <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
      <Spinner large />
    </div>
  );
}

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

interface AppShellProps {
  children: ReactNode;
}

export function AppShell({ 
  children 
}: AppShellProps) {
  const { status, signOut, user } = useAuth();
  const { stores, loading: storeLoading } = useStore();
  const { can } = usePermissions();
  const { t } = useI18n();
  const pathname = usePathname();
  const router = useRouter();
  const [navOpen, setNavOpen] = useState(false);
  // Mounted flag derived without setState-in-effect (avoids cascading renders).
  const mounted = useSyncExternalStore(
    () => () => {},
    () => true,
    () => false,
  );

  // Determine login URL based on current path
  const loginHref = useMemo(() => {
    if (pathname.startsWith("/restaurant/manage")) return "/restaurant/manage/login";
    if (pathname.startsWith("/admin")) return "/admin/login";
    return "/signin";
  }, [pathname]);

  // Only redirect after hydration: on the server and during the initial
  // client render the session snapshot is null, so acting on "anonymous"
  // then would bounce deep links to "/" (or "/login").
  useEffect(() => {
    if (mounted && status === "anonymous") router.replace(loginHref);
  }, [mounted, status, router, loginHref]);

  // While the session resolves, keep the spinner on screen but still render the
  // route below: Next's Cache Components validation needs every segment to be
  // rendered, and a conditional early return would drop it (which also surfaced
  // a dev-overlay error that blocked interaction).
  const ready = status === "authenticated";
  const noStores = ready && !storeLoading && stores.length === 0;
  const visibleNav = NAV_ITEMS.filter(
    (item) => !item.permission || can(item.permission),
  );

  return (
    <>
      {ready ? null : <FullPageSpinner />}
      <div
        className="shell"
        data-nav-open={navOpen ? "true" : "false"}
        style={ready ? undefined : { visibility: "hidden" }}
        aria-hidden={ready ? undefined : true}
      >
      <div
        className="sidebar-scrim"
        role="presentation"
        onClick={() => setNavOpen(false)}
      />
      <aside className="sidebar">
        <div className="sidebar-brand">
          <Wordmark />
        </div>
        <nav className="sidebar-nav" aria-label={t("app.partner")}>
          {visibleNav.map((item) => {
            const Icon = item.icon;
            const active = isActive(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className="sidebar-link"
                aria-current={active ? "page" : undefined}
                onClick={() => setNavOpen(false)}
              >
                <Icon size={18} />
                <span>{t(item.labelKey)}</span>
              </Link>
            );
          })}
        </nav>
        <div className="sidebar-foot stack stack-sm">
          {user ? (
            <p className="num" style={{ fontSize: "0.82rem", opacity: 0.8 }}>
              {user.phone_e164}
            </p>
          ) : null}
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void signOut()}
            style={{ justifyContent: "flex-start", color: "inherit" }}
          >
            <IconLogout size={16} />
            {t("nav.signOut")}
          </Button>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button
            type="button"
            className="btn btn-ghost btn-icon sidebar-toggle"
            aria-label={navOpen ? t("nav.closeNav") : t("nav.openNav")}
            aria-expanded={navOpen}
            onClick={() => setNavOpen((open) => !open)}
          >
            {navOpen ? <IconClose size={20} /> : <IconMenuLines size={20} />}
          </button>
          <div className="grow">
            <StoreSwitcher />
          </div>
          <LanguageSwitcher />
        </header>

        <main id="main-content" className="page">
          {noStores ? (
            <div className="card" style={{ maxWidth: 560, marginInline: "auto" }}>
              <div className="card-body">
                <div className="state">
                  <p className="state-title">{t("auth.notPartnerTitle")}</p>
                  <p className="muted">{t("auth.notPartnerBody")}</p>
                </div>
              </div>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
      </div>
    </>
  );
}
