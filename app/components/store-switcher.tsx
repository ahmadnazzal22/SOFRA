"use client";

import { useI18n } from "./locale-provider";
import { Select, SkeletonLines } from "./ui";
import { useStore } from "./store-provider";

export function StoreSwitcher() {
  const { t } = useI18n();
  const { stores, selectedStoreId, selectStore, loading } = useStore();

  if (loading) {
    return (
      <div style={{ width: 200 }}>
        <SkeletonLines count={1} />
      </div>
    );
  }

  if (stores.length === 0) return null;

  return (
    <label className="cluster" style={{ gap: 8 }}>
      <span className="sr-only">{t("topbar.store")}</span>
      <Select
        aria-label={t("store.switch")}
        value={selectedStoreId ?? ""}
        onChange={(event) => selectStore(event.target.value)}
        style={{ minWidth: 180 }}
      >
        {stores.map((store) => (
          <option key={store.id} value={store.id}>
            {store.name}
          </option>
        ))}
      </Select>
    </label>
  );
}
