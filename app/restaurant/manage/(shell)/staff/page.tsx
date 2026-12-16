"use client";

import { formatDate } from "@/lib/format";
import { PERMISSIONS, ROLE_LABELS } from "@/lib/permissions";
import { listStaff } from "@/lib/partner";
import { useAsync } from "@/lib/use-async";
import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import {
  Alert,
  AsyncBoundary,
  Card,
  CardBody,
  MemberStatusBadge,
  PageHead,
  PermissionDenied,
} from "@/components/ui";

export default function StaffPage() {
  const { t, locale } = useI18n();
  const { selectedStore, selectedStoreId } = useStore();
  const { can } = usePermissions();

  const canRead = can(PERMISSIONS.staffRead);

  const staff = useAsync(
    () => listStaff(selectedStoreId as string),
    [selectedStoreId],
    { enabled: Boolean(selectedStoreId) && canRead },
  );

  if (!selectedStore) return null;

  return (
    <div>
      <PageHead title={t("staff.title")} subtitle={t("staff.subtitle")} />

      {!canRead ? (
        <Card>
          <PermissionDenied />
        </Card>
      ) : (
        <div className="stack">
          <Alert variant="info">{t("staff.readOnly")}</Alert>
          <Alert variant="warning">
            <strong>{t("staff.inviteBlockedTitle")}</strong>
            <p className="muted" style={{ marginBlockStart: 4 }}>
              {t("staff.inviteBlockedBody")}
            </p>
          </Alert>

          <Card>
            <CardBody>
              <AsyncBoundary
                loading={staff.loading}
                error={staff.error}
                onRetry={staff.reload}
                empty={(staff.data?.length ?? 0) === 0}
                emptyTitle={t("staff.emptyTitle")}
                emptyBody={t("staff.emptyBody")}
              >
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th scope="col">{t("staff.colMember")}</th>
                        <th scope="col">{t("staff.colRole")}</th>
                        <th scope="col">{t("staff.colStatus")}</th>
                        <th scope="col">{t("staff.colJoined")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {staff.data?.map((member) => (
                        <tr key={member.membership_id}>
                          <td>
                            <div className="cluster">
                              <span className="avatar avatar-sm" aria-hidden>
                                {member.phone_e164.replace(/\D/g, "").slice(-2) || "?"}
                              </span>
                              <span className="num" dir="ltr">
                                {member.phone_e164}
                              </span>
                            </div>
                          </td>
                          <td>
                            {ROLE_LABELS[member.role_key]?.[locale] ?? member.role_name}
                          </td>
                          <td>
                            <MemberStatusBadge status={member.status} />
                          </td>
                          <td className="num">{formatDate(member.created_at, locale)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </AsyncBoundary>
            </CardBody>
          </Card>
        </div>
      )}
    </div>
  );
}
