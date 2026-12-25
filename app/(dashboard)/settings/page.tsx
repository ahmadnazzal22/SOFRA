"use client";

import type { MessageKey } from "@/lib/i18n";
import { PERMISSIONS, ROLE_LABELS, type PermissionKey } from "@/lib/permissions";
import { useAuth } from "@/components/auth-provider";
import { LanguageSwitcher } from "@/components/language-switcher";
import { useI18n } from "@/components/locale-provider";
import { useStore } from "@/components/store-provider";
import {
  ActiveBadge,
  Alert,
  Badge,
  Card,
  CardBody,
  CardHead,
  PageHead,
} from "@/components/ui";

const PERMISSION_KEYS: PermissionKey[] = Object.values(PERMISSIONS);

export default function SettingsPage() {
  const { t, locale } = useI18n();
  const { user } = useAuth();
  const { selectedStore, permissions } = useStore();

  if (!selectedStore) return null;

  const roleLabel =
    selectedStore.role_key && ROLE_LABELS[selectedStore.role_key]
      ? ROLE_LABELS[selectedStore.role_key][locale]
      : (selectedStore.role_name ?? t("common.none"));

  const granted = PERMISSION_KEYS.filter((key) => permissions.includes(key));

  return (
    <div className="stack" style={{ gap: "var(--s-5)" }}>
      <PageHead title={t("settings.title")} subtitle={t("settings.subtitle")} />

      <div className="grid grid-2">
        <Card>
          <CardHead
            title={t("settings.permissionsTitle")}
            subtitle={t("settings.permissionsBody")}
          />
          <CardBody className="stack">
            <div className="cluster-between">
              <span className="muted">{t("store.role")}</span>
              <Badge variant="info">{roleLabel}</Badge>
            </div>
            {granted.length === 0 ? (
              <p className="muted">{t("settings.noPermissions")}</p>
            ) : (
              <div className="pill-row">
                {granted.map((key) => (
                  <Badge key={key} variant="success">
                    {t(`perm.${key}` as MessageKey)}
                  </Badge>
                ))}
              </div>
            )}
            <p className="muted" style={{ fontSize: "0.82rem" }}>
              {t("settings.permissionCount", { count: granted.length })}
            </p>
          </CardBody>
        </Card>

        <Card>
          <CardHead title={t("settings.accountTitle")} />
          <CardBody>
            <dl className="kv">
              <dt>{t("settings.accountPhone")}</dt>
              <dd className="num" dir="ltr">
                {user?.phone_e164 ?? t("common.none")}
              </dd>
              <dt>{t("settings.accountStatus")}</dt>
              <dd>
                <Badge variant={user?.status === "active" ? "success" : "neutral"}>
                  {user?.status ?? t("common.unknown")}
                </Badge>
              </dd>
              <dt>{t("settings.accountRole")}</dt>
              <dd>{user?.global_role ?? t("common.none")}</dd>
            </dl>
          </CardBody>
        </Card>

        <Card>
          <CardHead title={t("settings.restaurantTitle")} />
          <CardBody>
            <dl className="kv">
              <dt>{t("topbar.store")}</dt>
              <dd>{selectedStore.name}</dd>
              <dt>{t("store.role")}</dt>
              <dd>{roleLabel}</dd>
              <dt>{t("store.branchCount")}</dt>
              <dd className="num">{selectedStore.branch_count}</dd>
              <dt>{t("overview.statStatus")}</dt>
              <dd>
                <ActiveBadge active={selectedStore.is_active} />
              </dd>
            </dl>
          </CardBody>
        </Card>

        <Card>
          <CardHead
            title={t("settings.languageTitle")}
            subtitle={t("settings.languageBody")}
          />
          <CardBody className="cluster">
            <LanguageSwitcher />
          </CardBody>
        </Card>
      </div>

      <div className="grid grid-2">
        <Alert variant="info">
          <strong>{t("settings.ordersTitle")}</strong>
          <p className="muted" style={{ marginBlockStart: 4 }}>
            {t("settings.ordersBody")}
          </p>
        </Alert>
        <Alert variant="info">
          <strong>{t("settings.reportsTitle")}</strong>
          <p className="muted" style={{ marginBlockStart: 4 }}>
            {t("settings.reportsBody")}
          </p>
        </Alert>
      </div>
    </div>
  );
}
