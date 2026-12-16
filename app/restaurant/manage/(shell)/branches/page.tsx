"use client";

import Link from "next/link";
import { useState } from "react";

import { ApiError } from "@/lib/api";
import { errorMessageKey } from "@/lib/errors";
import { createBranch, listBranches, listBrands } from "@/lib/partner";
import { PERMISSIONS } from "@/lib/permissions";
import { useAsync } from "@/lib/use-async";
import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import { useToast } from "@/components/toast-provider";
import { IconArrowEnd, IconPlus } from "@/components/icons";
import {
  Alert,
  AsyncBoundary,
  Button,
  Card,
  Field,
  Input,
  Modal,
  PageHead,
  PermissionDenied,
  ReviewBadge,
  Select,
  Textarea,
} from "@/components/ui";

const COMMON_TIMEZONES = [
  "Asia/Amman",
  "Asia/Riyadh",
  "Asia/Dubai",
  "Asia/Beirut",
  "Asia/Baghdad",
  "Asia/Kuwait",
  "Asia/Qatar",
  "Africa/Cairo",
  "Europe/London",
  "UTC",
];

export default function BranchesPage() {
  const { t } = useI18n();
  const { selectedStoreId, selectedStore } = useStore();
  const { can } = usePermissions();
  const [createOpen, setCreateOpen] = useState(false);

  const canRead = can(PERMISSIONS.storeProfileRead);
  const canCreate = can(PERMISSIONS.storeSettingsManage);

  const branches = useAsync(
    () => listBranches(selectedStoreId as string),
    [selectedStoreId],
    { enabled: Boolean(selectedStoreId) && canRead },
  );

  if (!selectedStore) return null;

  return (
    <div>
      <PageHead
        title={t("branches.title")}
        subtitle={t("branches.subtitle")}
        actions={
          canCreate ? (
            <Button variant="primary" onClick={() => setCreateOpen(true)}>
              <IconPlus size={18} />
              {t("branches.add")}
            </Button>
          ) : null
        }
      />

      {!canRead ? (
        <Card>
          <PermissionDenied />
        </Card>
      ) : (
        <Card>
          <AsyncBoundary
            loading={branches.loading}
            error={branches.error}
            onRetry={branches.reload}
            empty={(branches.data?.length ?? 0) === 0}
            emptyTitle={t("branches.emptyTitle")}
            emptyBody={t("branches.emptyBody")}
          >
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">{t("branches.colName")}</th>
                    <th scope="col">{t("branches.colArea")}</th>
                    <th scope="col">{t("branches.colReview")}</th>
                    <th scope="col">{t("common.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {branches.data?.map((branch) => (
                    <tr key={branch.id}>
                      <td>
                        <strong>{branch.name}</strong>
                      </td>
                      <td>
                        {[branch.city, branch.district].filter(Boolean).join(" · ") ||
                          branch.address ||
                          t("common.none")}
                      </td>
                      <td>
                        <ReviewBadge status={branch.review_status} />
                      </td>
                      <td>
                        <Link
                          className="btn btn-ghost btn-sm"
                          href={`/branches/${branch.id}`}
                        >
                          {t("common.view")}
                          <IconArrowEnd size={16} />
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </AsyncBoundary>
        </Card>
      )}

      <CreateBranchModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={() => {
          setCreateOpen(false);
          branches.reload();
        }}
      />
    </div>
  );
}

function CreateBranchModal({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: () => void;
}) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { notify } = useToast();

  const brands = useAsync(() => listBrands(), [open], { enabled: open });

  const [name, setName] = useState("");
  const [brandId, setBrandId] = useState("");
  const [timezone, setTimezone] = useState("Asia/Amman");
  const [address, setAddress] = useState("");
  const [latitude, setLatitude] = useState("");
  const [longitude, setLongitude] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  function reset() {
    setName("");
    setBrandId("");
    setTimezone("Asia/Amman");
    setAddress("");
    setLatitude("");
    setLongitude("");
    setError(null);
    setNameError(null);
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!selectedStoreId) return;
    if (!name.trim()) {
      setNameError(t("common.required"));
      return;
    }
    const hasLat = latitude.trim() !== "";
    const hasLng = longitude.trim() !== "";
    if (hasLat !== hasLng) {
      setError(t("branches.locationPair"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await createBranch(selectedStoreId, {
        name: name.trim(),
        brand_id: brandId || brands.data?.[0]?.id || "",
        timezone_name: timezone.trim(),
        address: address.trim() || null,
        latitude: hasLat ? Number(latitude) : null,
        longitude: hasLng ? Number(longitude) : null,
      });
      notify("success", t("branches.createSuccess"));
      reset();
      onCreated();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  const brandOptions = brands.data ?? [];

  return (
    <Modal
      open={open}
      title={t("branches.createTitle")}
      onClose={() => {
        reset();
        onClose();
      }}
      footer={
        <>
          <Button
            variant="ghost"
            onClick={() => {
              reset();
              onClose();
            }}
          >
            {t("common.cancel")}
          </Button>
          <Button
            variant="primary"
            form="create-branch-form"
            type="submit"
            loading={submitting}
          >
            {t("branches.createSubmit")}
          </Button>
        </>
      }
    >
      <form id="create-branch-form" className="stack" onSubmit={handleSubmit} noValidate>
        {error ? <Alert variant="error">{error}</Alert> : null}
        {brandOptions.length === 0 && !brands.loading ? (
          <Alert variant="warning">{t("branches.noBrands")}</Alert>
        ) : null}

        <Field label={t("branches.fieldName")} htmlFor="branch-name" required error={nameError ?? undefined}>
          <Input
            id="branch-name"
            value={name}
            invalid={Boolean(nameError)}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>

        <Field
          label={t("branches.fieldBrand")}
          htmlFor="branch-brand"
          required
          hint={t("branches.brandNote")}
        >
          <Select
            id="branch-brand"
            value={brandId || brandOptions[0]?.id || ""}
            onChange={(event) => setBrandId(event.target.value)}
            disabled={brands.loading}
          >
            {brandOptions.map((brand) => (
              <option key={brand.id} value={brand.id}>
                {brand.name}
              </option>
            ))}
          </Select>
        </Field>

        <Field label={t("branches.fieldTimezone")} htmlFor="branch-tz" required>
          <Input
            id="branch-tz"
            list="timezone-options"
            dir="ltr"
            value={timezone}
            onChange={(event) => setTimezone(event.target.value)}
          />
          <datalist id="timezone-options">
            {COMMON_TIMEZONES.map((zone) => (
              <option key={zone} value={zone} />
            ))}
          </datalist>
        </Field>

        <Field label={t("branches.fieldAddress")} htmlFor="branch-address">
          <Textarea
            id="branch-address"
            value={address}
            onChange={(event) => setAddress(event.target.value)}
          />
        </Field>

        <div className="grid grid-2">
          <Field label={t("branches.fieldLat")} htmlFor="branch-lat">
            <Input
              id="branch-lat"
              dir="ltr"
              inputMode="decimal"
              value={latitude}
              onChange={(event) => setLatitude(event.target.value)}
            />
          </Field>
          <Field label={t("branches.fieldLng")} htmlFor="branch-lng">
            <Input
              id="branch-lng"
              dir="ltr"
              inputMode="decimal"
              value={longitude}
              onChange={(event) => setLongitude(event.target.value)}
            />
          </Field>
        </div>
      </form>
    </Modal>
  );
}
