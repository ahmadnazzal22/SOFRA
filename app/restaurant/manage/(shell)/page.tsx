"use client";

import Link from "next/link";

import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import {
  ActiveBadge,
  Alert,
  AsyncBoundary,
  Card,
  CardHead,
  ReviewBadge,
  Spinner,
} from "@/components/ui";
import {
  IconArrowEnd,
  IconBranch,
  IconMenuBook,
  IconReceipt,
  IconStaff,
} from "@/components/icons";
import { getStore } from "@/lib/partner";
import { PERMISSIONS, ROLE_LABELS } from "@/lib/permissions";
import { useAsync } from "@/lib/use-async";

export default function OverviewPage() {
  const { t, locale } = useI18n();
  const { selectedStore, selectedStoreId, permissions, loading: storeLoading } = useStore();
  const { can } = usePermissions();

  const detail = useAsync(
    () => getStore(selectedStoreId as string),
    [selectedStoreId],
    { enabled: Boolean(selectedStoreId) },
  );

  if (storeLoading) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <Spinner large />
      </div>
    );
  }

  if (!selectedStore) {
    return (
      <div style={{ display: "grid", placeItems: "center", minHeight: "100dvh" }}>
        <p>{t("store.noStoresTitle")}</p>
      </div>
    );
  }

  const roleLabel =
    selectedStore.role_key && ROLE_LABELS[selectedStore.role_key]
      ? ROLE_LABELS[selectedStore.role_key][locale]
      : (selectedStore.role_name ?? t("common.none"));

  const branches = detail.data?.branches ?? [];

  return (
    <div className="stack" style={{ gap: "var(--s-5)" }}>
      <div className="page-head">
        <div className="page-title">
          <h1>{t("overview.title")}</h1>
          <p className="muted">{t("overview.subtitle")}</p>
        </div>
        <ActiveBadge active={selectedStore.is_active} />
      </div>

      <div className="grid grid-3">
        <div className="stat">
          <span className="stat-value num">{selectedStore.branch_count}</span>
          <span className="stat-label">{t("overview.statBranches")}</span>
        </div>
        <div className="stat">
          <span className="stat-value" style={{ fontSize: "1.35rem" }}>
            {roleLabel}
          </span>
          <span className="stat-label">{t("overview.statRole")}</span>
        </div>
        <div className="stat">
          <span className="stat-value num">{permissions.length}</span>
          <span className="stat-label">{t("overview.statPermissions")}</span>
        </div>
      </div>

      <section>
        <h2 className="section-title">{t("overview.quickTitle")}</h2>
        <div className="grid grid-3">
          {can(PERMISSIONS.storeProfileRead) ? (
            <QuickCard
              href="/restaurant/manage/branches"
              icon={<IconBranch size={22} />}
              title={t("overview.quickBranches")}
              body={t("overview.quickBranchesBody")}
            />
          ) : null}
          {can(PERMISSIONS.ordersRead) ? (
            <QuickCard
              href="/restaurant/manage/orders"
              icon={<IconReceipt size={22} />}
              title={t("overview.ordersTitle")}
              body={t("overview.ordersBody")}
            />
          ) : null}
          {can(PERMISSIONS.menuRead) ? (
            <QuickCard
              href="/restaurant/manage/menu"
              icon={<IconMenuBook size={22} />}
              title={t("overview.quickMenu")}
              body={t("overview.quickMenuBody")}
            />
          ) : null}
          {can(PERMISSIONS.staffRead) ? (
            <QuickCard
              href="/restaurant/manage/staff"
              icon={<IconStaff size={22} />}
              title={t("overview.quickStaff")}
              body={t("overview.quickStaffBody")}
            />
          ) : null}
        </div>
      </section>

      <Card>
        <CardHead title={t("overview.branchList")} />
        <AsyncBoundary
          loading={detail.loading}
          error={detail.error}
          onRetry={detail.reload}
          empty={branches.length === 0}
          emptyTitle={t("branches.emptyTitle")}
          emptyBody={t("overview.noBranches")}
        >
          <ul className="list-rows">
            {branches.map((branch) => (
              <li key={branch.id} className="list-row">
                <div className="cluster">
                  <span className="avatar avatar-sm" aria-hidden>
                    {branch.name.charAt(0)}
                  </span>
                  <div className="stack stack-sm" style={{ gap: 2 }}>
                    <strong>{branch.name}</strong>
                    <span className="muted" style={{ fontSize: "0.85rem" }}>
                      {[branch.city, branch.district].filter(Boolean).join(" · ") ||
                        branch.address ||
                        t("common.none")}
                    </span>
                  </div>
                </div>
                <div className="cluster">
                  <ReviewBadge status={branch.review_status} />
                  <Link className="btn btn-ghost btn-sm" href={`/restaurant/manage/branches/${branch.id}`}>
                    {t("overview.viewBranch")}
                    <IconArrowEnd size={16} />
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </AsyncBoundary>
      </Card>

      <div className="grid grid-2">
        <Alert variant="info">
          <strong>{t("overview.reportsTitle")}</strong>
          <p className="muted" style={{ marginBlockStart: 4 }}>
            {t("overview.reportsBody")}
          </p>
        </Alert>
      </div>
    </div>
  );
}

function QuickCard({
  href,
  icon,
  title,
  body,
}: {
  href: string;
  icon: React.ReactNode;
  title: string;
  body: string;
}) {
  return (
    <Link href={href} className="card" style={{ display: "block" }}>
      <div className="card-body stack stack-sm">
        <span
          aria-hidden
          style={{
            display: "grid",
            placeItems: "center",
            width: 44,
            height: 44,
            borderRadius: 12,
            background: "var(--primary-soft)",
            color: "var(--primary-deep)",
          }}
        >
          {icon}
        </span>
        <h3>{title}</h3>
        <p className="muted">{body}</p>
        <span className="cluster" style={{ color: "var(--primary-deep)", fontWeight: 600 }}>
          <IconArrowEnd size={16} />
        </span>
      </div>
    </Link>
  );
}
