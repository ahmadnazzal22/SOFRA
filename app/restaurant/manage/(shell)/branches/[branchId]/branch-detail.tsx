"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useId, useState } from "react";

import { ApiError } from "@/lib/api";
import { errorMessageKey, isNotFound } from "@/lib/errors";
import { formatTime, weekdayName } from "@/lib/format";
import { PERMISSIONS } from "@/lib/permissions";
import {
  createOpeningHour,
  getBranch,
  listOpeningHours,
  updateBranchLocation,
  updateBranchProfile,
  updateBranchSettings,
  updateOpeningHour,
} from "@/lib/partner";
import type { Branch } from "@/lib/types";
import { useAsync } from "@/lib/use-async";
import { IconChevronStart, IconPlus } from "@/components/icons";
import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import { useToast } from "@/components/toast-provider";
import {
  Alert,
  AsyncBoundary,
  Button,
  Card,
  CardBody,
  CardHead,
  ErrorState,
  Field,
  Input,
  NotFoundState,
  PermissionDenied,
  ReviewBadge,
  Select,
  Spinner,
  Switch,
  TabPanel,
  Tabs,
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

const DAYS = [0, 1, 2, 3, 4, 5, 6];

type TabId = "profile" | "location" | "hours" | "settings";

export function BranchDetail() {
  const { t } = useI18n();
  const params = useParams<{ branchId: string }>();
  const branchId = params.branchId;
  const { selectedStore, selectedStoreId } = useStore();
  const { can } = usePermissions();
  const tabsBaseId = useId();
  const [active, setActive] = useState<TabId>("profile");

  const canRead = can(PERMISSIONS.storeProfileRead);

  const query = useAsync(
    () => getBranch(selectedStoreId as string, branchId),
    [selectedStoreId, branchId],
    { enabled: Boolean(selectedStoreId) && Boolean(branchId) && canRead },
  );

  // A tab panel's saved response overrides the last fetch until a refresh.
  const [edited, setEdited] = useState<Branch | null>(null);
  const data = edited ?? query.data;

  if (!selectedStore) return null;

  if (!canRead) {
    return (
      <Card>
        <PermissionDenied />
      </Card>
    );
  }

  const tabs = [
    { id: "profile", label: t("branch.tabProfile") },
    { id: "location", label: t("branch.tabLocation") },
    { id: "hours", label: t("branch.tabHours") },
    { id: "settings", label: t("branch.tabSettings") },
  ];

  const header = (
    <div className="page-head">
      <div className="page-title">
        <h1>{data ? data.name : t("common.loading")}</h1>
        {data ? (
          <p className="muted">
            {[data.city, data.district].filter(Boolean).join(" · ") ||
              data.address ||
              t("common.none")}
          </p>
        ) : null}
      </div>
      <div className="cluster">
        {data ? <ReviewBadge status={data.review_status} /> : null}
        <Link href="/branches" className="btn btn-secondary btn-sm">
          <IconChevronStart size={16} />
          {t("common.back")}
        </Link>
      </div>
    </div>
  );

  if (query.error) {
    return (
      <div>
        {header}
        <Card>
          {isNotFound(query.error) ? (
            <NotFoundState
              title={t("branch.notFoundTitle")}
              body={t("branch.notFoundBody")}
            />
          ) : (
            <ErrorState error={query.error} onRetry={query.reload} />
          )}
        </Card>
      </div>
    );
  }

  if (!data) {
    return (
      <div>
        {header}
        <Card>
          <Spinner />
        </Card>
      </div>
    );
  }

  const canEditProfile = can(PERMISSIONS.storeProfileManage);
  const canEditSettings = can(PERMISSIONS.storeSettingsManage);

  return (
    <div>
      {header}
      <Tabs
        items={tabs}
        value={active}
        onChange={(id) => setActive(id as TabId)}
        label={t("branch.tabProfile")}
        baseId={tabsBaseId}
      />
      <div style={{ marginBlockStart: "var(--s-4)" }}>
        <TabPanel id="profile" baseId={tabsBaseId} hidden={active !== "profile"}>
          <ProfileTab
            branch={data}
            canManage={canEditProfile}
            onUpdated={setEdited}
          />
        </TabPanel>
        <TabPanel id="location" baseId={tabsBaseId} hidden={active !== "location"}>
          <LocationTab
            branch={data}
            canManage={canEditProfile}
            onUpdated={setEdited}
          />
        </TabPanel>
        <TabPanel id="hours" baseId={tabsBaseId} hidden={active !== "hours"}>
          <HoursTab
            storeId={selectedStoreId as string}
            branchId={data.id}
            canManage={canEditSettings}
          />
        </TabPanel>
        <TabPanel id="settings" baseId={tabsBaseId} hidden={active !== "settings"}>
          <SettingsTab
            branch={data}
            canManage={canEditSettings}
            onUpdated={setEdited}
          />
        </TabPanel>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ profile */

function ProfileTab({
  branch,
  canManage,
  onUpdated,
}: {
  branch: Branch;
  canManage: boolean;
  onUpdated: (branch: Branch) => void;
}) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { notify } = useToast();
  const [name, setName] = useState(branch.name);
  const [address, setAddress] = useState(branch.address ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!selectedStoreId) return;
    if (!name.trim()) {
      setNameError(t("common.required"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const updated = await updateBranchProfile(selectedStoreId, branch.id, {
        name: name.trim(),
        address: address.trim() || null,
      });
      onUpdated(updated);
      notify("success", t("branch.profileSaved"));
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHead title={t("branch.profileTitle")} subtitle={t("branch.profileSubtitle")} />
      <CardBody>
        {!canManage ? <Alert variant="info">{t("branch.readOnlyNote")}</Alert> : null}
        <form className="stack" onSubmit={handleSubmit} noValidate>
          {error ? <Alert variant="error">{error}</Alert> : null}
          <Field
            label={t("branches.fieldName")}
            htmlFor="branch-name"
            required
            error={nameError ?? undefined}
          >
            <Input
              id="branch-name"
              value={name}
              invalid={Boolean(nameError)}
              disabled={!canManage}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
          <Field label={t("branches.fieldAddress")} htmlFor="branch-address">
            <Textarea
              id="branch-address"
              value={address}
              disabled={!canManage}
              onChange={(event) => setAddress(event.target.value)}
            />
          </Field>
          <div className="cluster">
            <Button type="submit" variant="primary" loading={submitting} disabled={!canManage}>
              {t("common.save")}
            </Button>
            <span className="muted">{t("branch.reviewLabel")}:&nbsp;
              <ReviewBadge status={branch.review_status} />
            </span>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}

/* ----------------------------------------------------------------- location */

function LocationTab({
  branch,
  canManage,
  onUpdated,
}: {
  branch: Branch;
  canManage: boolean;
  onUpdated: (branch: Branch) => void;
}) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { notify } = useToast();
  const [latitude, setLatitude] = useState(
    branch.latitude === null ? "" : String(branch.latitude),
  );
  const [longitude, setLongitude] = useState(
    branch.longitude === null ? "" : String(branch.longitude),
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);

  const hasLocation = branch.latitude !== null && branch.longitude !== null;

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!selectedStoreId) return;
    const lat = Number(latitude);
    const lng = Number(longitude);
    if (
      latitude.trim() === "" ||
      longitude.trim() === "" ||
      Number.isNaN(lat) ||
      Number.isNaN(lng) ||
      lat < -90 ||
      lat > 90 ||
      lng < -180 ||
      lng > 180
    ) {
      setFieldError(t("branch.locationHint"));
      return;
    }
    setFieldError(null);
    setSubmitting(true);
    setError(null);
    try {
      const updated = await updateBranchLocation(selectedStoreId, branch.id, {
        latitude: lat,
        longitude: lng,
      });
      onUpdated(updated);
      notify("success", t("branch.locationSaved"));
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHead title={t("branch.locationTitle")} subtitle={t("branch.locationSubtitle")} />
      <CardBody className="stack">
        <dl className="kv">
          <dt>{t("branch.locationCurrent")}</dt>
          <dd className="num" dir="ltr">
            {hasLocation
              ? `${branch.latitude}, ${branch.longitude}`
              : t("branch.locationNone")}
          </dd>
        </dl>
        {!canManage ? <Alert variant="info">{t("branch.readOnlyNote")}</Alert> : null}
        <form className="stack" onSubmit={handleSubmit} noValidate>
          {error ? <Alert variant="error">{error}</Alert> : null}
          <div className="grid grid-2">
            <Field
              label={t("branches.fieldLat")}
              htmlFor="branch-lat"
              required
              error={fieldError ?? undefined}
            >
              <Input
                id="branch-lat"
                dir="ltr"
                inputMode="decimal"
                value={latitude}
                invalid={Boolean(fieldError)}
                disabled={!canManage}
                onChange={(event) => setLatitude(event.target.value)}
              />
            </Field>
            <Field label={t("branches.fieldLng")} htmlFor="branch-lng" required>
              <Input
                id="branch-lng"
                dir="ltr"
                inputMode="decimal"
                value={longitude}
                invalid={Boolean(fieldError)}
                disabled={!canManage}
                onChange={(event) => setLongitude(event.target.value)}
              />
            </Field>
          </div>
          <p className="hint">{t("branch.locationHint")}</p>
          <div className="cluster">
            <Button type="submit" variant="primary" loading={submitting} disabled={!canManage}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}

/* -------------------------------------------------------------------- hours */

function HoursTab({
  storeId,
  branchId,
  canManage,
}: {
  storeId: string;
  branchId: string;
  canManage: boolean;
}) {
  const { t, locale } = useI18n();
  const { notify } = useToast();
  const hours = useAsync(() => listOpeningHours(storeId, branchId), [storeId, branchId]);

  const [dayOfWeek, setDayOfWeek] = useState(0);
  const [opens, setOpens] = useState("09:00");
  const [closes, setCloses] = useState("17:00");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  async function handleAdd(event: React.FormEvent) {
    event.preventDefault();
    if (opens === closes) {
      setError(t("branch.hoursInvalid"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await createOpeningHour(storeId, branchId, {
        day_of_week: dayOfWeek,
        opens_at: opens,
        closes_at: closes,
      });
      notify("success", t("branch.hoursAddSuccess"));
      hours.reload();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  async function toggleActive(hourId: string, next: boolean) {
    setBusyId(hourId);
    setError(null);
    try {
      await updateOpeningHour(storeId, branchId, hourId, { is_active: next });
      notify("success", t("branch.hoursUpdateSuccess"));
      hours.reload();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setBusyId(null);
    }
  }

  return (
    <Card>
      <CardHead title={t("branch.hoursTitle")} subtitle={t("branch.hoursSubtitle")} />
      <CardBody className="stack">
        {!canManage ? <Alert variant="info">{t("branch.readOnlyNote")}</Alert> : null}
        {error ? <Alert variant="error">{error}</Alert> : null}

        <AsyncBoundary
          loading={hours.loading}
          error={hours.error}
          onRetry={hours.reload}
          empty={(hours.data?.length ?? 0) === 0}
          emptyTitle={t("branch.hoursEmpty")}
        >
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">{t("branch.hoursColDay")}</th>
                  <th scope="col">{t("branch.hoursColOpens")}</th>
                  <th scope="col">{t("branch.hoursColCloses")}</th>
                  <th scope="col">{t("common.active")}</th>
                </tr>
              </thead>
              <tbody>
                {hours.data?.map((hour) => (
                  <tr key={hour.id}>
                    <td>{weekdayName(hour.day_of_week, locale)}</td>
                    <td className="num" dir="ltr">
                      {formatTime(hour.opens_at, locale)}
                    </td>
                    <td className="num" dir="ltr">
                      {formatTime(hour.closes_at, locale)}
                    </td>
                    <td>
                      <Switch
                        checked={hour.is_active}
                        disabled={!canManage || busyId === hour.id}
                        label={t("branch.hoursToggle")}
                        onChange={(next) => void toggleActive(hour.id, next)}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </AsyncBoundary>

        {canManage ? (
          <form className="stack" onSubmit={handleAdd} noValidate>
            <div className="grid grid-3">
              <Field label={t("branch.hoursColDay")} htmlFor="hour-day">
                <Select
                  id="hour-day"
                  value={dayOfWeek}
                  onChange={(event) => setDayOfWeek(Number(event.target.value))}
                >
                  {DAYS.map((day) => (
                    <option key={day} value={day}>
                      {weekdayName(day, locale)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={t("branch.hoursColOpens")} htmlFor="hour-opens">
                <Input
                  id="hour-opens"
                  type="time"
                  dir="ltr"
                  value={opens}
                  onChange={(event) => setOpens(event.target.value)}
                />
              </Field>
              <Field label={t("branch.hoursColCloses")} htmlFor="hour-closes">
                <Input
                  id="hour-closes"
                  type="time"
                  dir="ltr"
                  value={closes}
                  onChange={(event) => setCloses(event.target.value)}
                />
              </Field>
            </div>
            <div className="cluster">
              <Button type="submit" variant="secondary" loading={submitting}>
                <IconPlus size={16} />
                {t("branch.hoursAdd")}
              </Button>
            </div>
          </form>
        ) : null}
      </CardBody>
    </Card>
  );
}

/* ----------------------------------------------------------------- settings */

function SettingsTab({
  branch,
  canManage,
  onUpdated,
}: {
  branch: Branch;
  canManage: boolean;
  onUpdated: (branch: Branch) => void;
}) {
  const { t } = useI18n();
  const { selectedStoreId } = useStore();
  const { notify } = useToast();
  const [timezone, setTimezone] = useState(branch.timezone_name);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!selectedStoreId) return;
    if (!timezone.trim()) {
      setFieldError(t("common.required"));
      return;
    }
    setFieldError(null);
    setSubmitting(true);
    setError(null);
    try {
      const updated = await updateBranchSettings(selectedStoreId, branch.id, {
        timezone_name: timezone.trim(),
      });
      onUpdated(updated);
      notify("success", t("branch.settingsSaved"));
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card>
      <CardHead
        title={t("branch.settingsTitle")}
        subtitle={t("branch.settingsSubtitle")}
      />
      <CardBody className="stack">
        {!canManage ? <Alert variant="info">{t("branch.readOnlyNote")}</Alert> : null}
        <form className="stack" onSubmit={handleSubmit} noValidate>
          {error ? <Alert variant="error">{error}</Alert> : null}
          <Field
            label={t("branch.settingsTimezone")}
            htmlFor="branch-tz"
            required
            hint={t("branch.settingsHint")}
            error={fieldError ?? undefined}
          >
            <Input
              id="branch-tz"
              dir="ltr"
              list="branch-timezone-options"
              value={timezone}
              invalid={Boolean(fieldError)}
              disabled={!canManage}
              onChange={(event) => setTimezone(event.target.value)}
            />
            <datalist id="branch-timezone-options">
              {COMMON_TIMEZONES.map((zone) => (
                <option key={zone} value={zone} />
              ))}
            </datalist>
          </Field>
          <div className="cluster">
            <Button type="submit" variant="primary" loading={submitting} disabled={!canManage}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      </CardBody>
    </Card>
  );
}
