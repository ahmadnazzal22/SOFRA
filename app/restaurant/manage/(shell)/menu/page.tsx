"use client";

import { useState } from "react";

import { ApiError } from "@/lib/api";
import { errorMessageKey } from "@/lib/errors";
import { formatMoney } from "@/lib/format";
import { PERMISSIONS } from "@/lib/permissions";
import {
  createCategory,
  createItem,
  createMenu,
  getMenuCatalog,
  listBranches,
  listMenus,
  setItemPrice,
  updateCategory,
  updateItem,
  updateMenu,
} from "@/lib/partner";
import type { CatalogItem, Category, Item, Menu } from "@/lib/types";
import { useAsync } from "@/lib/use-async";
import { IconEdit, IconPlus } from "@/components/icons";
import { useI18n } from "@/components/locale-provider";
import { usePermissions } from "@/components/permission-gate";
import { useStore } from "@/components/store-provider";
import { useToast } from "@/components/toast-provider";
import {
  ActiveBadge,
  Alert,
  AsyncBoundary,
  Badge,
  Button,
  Card,
  CardBody,
  CardHead,
  Field,
  Input,
  Modal,
  PageHead,
  PermissionDenied,
  Select,
  Switch,
  Textarea,
} from "@/components/ui";

const CURRENCIES = ["JOD", "USD", "EUR", "SAR", "AED", "KWD", "QAR", "EGP"];

export default function MenuPage() {
  const { t, locale } = useI18n();
  const { selectedStore, selectedStoreId } = useStore();
  const { can } = usePermissions();
  const canRead = can(PERMISSIONS.menuRead);
  const canManage = can(PERMISSIONS.menuManage);

  const branches = useAsync(
    () => listBranches(selectedStoreId as string),
    [selectedStoreId],
    { enabled: Boolean(selectedStoreId) && canRead },
  );
  // The first branch is the default; an explicit choice wins while it stays
  // valid, so the selection is derived and never written from an effect.
  const [branchChoice, setBranchChoice] = useState("");
  const branchOptions = branches.data ?? [];
  const branchId = branchOptions.some((branch) => branch.id === branchChoice)
    ? branchChoice
    : (branchOptions[0]?.id ?? "");

  const menus = useAsync(
    () => listMenus(selectedStoreId as string, branchId),
    [selectedStoreId, branchId],
    { enabled: Boolean(selectedStoreId && branchId) && canRead },
  );

  const [menuChoice, setMenuChoice] = useState("");
  const menuOptions = menus.data ?? [];
  const selectedMenuId = menuOptions.some((menu) => menu.id === menuChoice)
    ? menuChoice
    : (menuOptions[0]?.id ?? "");

  const catalog = useAsync(
    () => getMenuCatalog(selectedStoreId as string, branchId, selectedMenuId),
    [selectedStoreId, branchId, selectedMenuId],
    { enabled: Boolean(selectedStoreId && branchId && selectedMenuId) && canRead },
  );

  const [menuModal, setMenuModal] = useState<{ open: boolean; menu?: Menu }>({
    open: false,
  });
  const [categoryModal, setCategoryModal] = useState<{
    open: boolean;
    category?: Category;
  }>({ open: false });
  const [itemModal, setItemModal] = useState<{
    open: boolean;
    categoryId: string;
    item?: Item;
  }>({ open: false, categoryId: "" });
  const [priceModal, setPriceModal] = useState<{ open: boolean; item?: CatalogItem }>(
    { open: false },
  );

  if (!selectedStore) return null;

  const storeId = selectedStoreId as string;
  const selectedMenu = menuOptions.find((menu) => menu.id === selectedMenuId) ?? null;

  return (
    <div>
      <PageHead
        title={t("menu.title")}
        subtitle={t("menu.subtitle")}
        actions={
          canManage && branchId ? (
            <Button variant="primary" onClick={() => setMenuModal({ open: true })}>
              <IconPlus size={18} />
              {t("menu.add")}
            </Button>
          ) : null
        }
      />

      {!canRead ? (
        <Card>
          <PermissionDenied />
        </Card>
      ) : (
        <div className="stack">
          <Card>
            <CardBody className="cluster-between">
              <Field label={t("menu.selectBranch")} htmlFor="menu-branch">
                <Select
                  id="menu-branch"
                  value={branchId}
                  disabled={branches.loading || branchOptions.length === 0}
                  onChange={(event) => setBranchChoice(event.target.value)}
                >
                  {branchOptions.length === 0 ? (
                    <option value="">{t("common.none")}</option>
                  ) : null}
                  {branchOptions.map((branch) => (
                    <option key={branch.id} value={branch.id}>
                      {branch.name}
                    </option>
                  ))}
                </Select>
              </Field>
            </CardBody>
          </Card>

          {branchOptions.length === 0 ? (
            <Card>
              <AsyncBoundary
                loading={branches.loading}
                error={branches.error}
                onRetry={branches.reload}
                empty={!branches.loading && !branches.error}
                emptyTitle={t("branches.emptyTitle")}
                emptyBody={t("menu.noBranch")}
              >
                {null}
              </AsyncBoundary>
            </Card>
          ) : (
            <div className="menu-layout">
              <Card>
                <CardHead title={t("menu.branchMenu")} />
                <CardBody>
                  <AsyncBoundary
                    loading={menus.loading}
                    error={menus.error}
                    onRetry={menus.reload}
                    empty={(menus.data?.length ?? 0) === 0}
                    emptyTitle={t("menu.emptyTitle")}
                    emptyBody={t("menu.emptyBody")}
                    emptyAction={
                      canManage ? (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setMenuModal({ open: true })}
                        >
                          <IconPlus size={16} />
                          {t("menu.add")}
                        </Button>
                      ) : null
                    }
                  >
                    <div className="stack stack-sm">
                      {menuOptions.map((menu) => (
                        <button
                          key={menu.id}
                          type="button"
                          className="menu-item-button"
                          aria-current={menu.id === selectedMenuId}
                          onClick={() => setMenuChoice(menu.id)}
                        >
                          <span className="cluster-between">
                            <strong>{menu.name}</strong>
                            <ActiveBadge active={menu.is_active} />
                          </span>
                          {menu.description ? (
                            <span className="muted" style={{ fontSize: "0.85rem" }}>
                              {menu.description}
                            </span>
                          ) : null}
                        </button>
                      ))}
                    </div>
                  </AsyncBoundary>
                </CardBody>
              </Card>

              <Card>
                <CardHead
                  title={selectedMenu ? selectedMenu.name : t("menu.catalogTitle")}
                  subtitle={selectedMenu?.description ?? undefined}
                  actions={
                    selectedMenu && canManage ? (
                      <div className="cluster">
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setMenuModal({ open: true, menu: selectedMenu })}
                        >
                          <IconEdit size={16} />
                          {t("common.edit")}
                        </Button>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setCategoryModal({ open: true })}
                        >
                          <IconPlus size={16} />
                          {t("menu.addCategory")}
                        </Button>
                      </div>
                    ) : null
                  }
                />
                <CardBody>
                  {!selectedMenu ? (
                    <div className="state">
                      <p className="state-title">{t("menu.selectMenu")}</p>
                      <p className="muted">{t("menu.selectMenuHint")}</p>
                    </div>
                  ) : (
                    <AsyncBoundary
                      loading={catalog.loading}
                      error={catalog.error}
                      onRetry={catalog.reload}
                      empty={(catalog.data?.categories.length ?? 0) === 0}
                      emptyTitle={t("menu.categoriesEmpty")}
                      emptyAction={
                        canManage ? (
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => setCategoryModal({ open: true })}
                          >
                            <IconPlus size={16} />
                            {t("menu.addCategory")}
                          </Button>
                        ) : null
                      }
                    >
                      {catalog.data?.categories.map((category) => (
                        <section key={category.id} className="catalog-category">
                          <header className="catalog-category-head">
                            <div className="stack stack-sm" style={{ gap: 2 }}>
                              <span className="cluster">
                                <strong>{category.name}</strong>
                                <ActiveBadge active={category.is_active} />
                              </span>
                              {category.description ? (
                                <span className="muted" style={{ fontSize: "0.85rem" }}>
                                  {category.description}
                                </span>
                              ) : null}
                            </div>
                            {canManage ? (
                              <div className="cluster">
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() =>
                                    setCategoryModal({ open: true, category })
                                  }
                                >
                                  <IconEdit size={16} />
                                  {t("common.edit")}
                                </Button>
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  onClick={() =>
                                    setItemModal({
                                      open: true,
                                      categoryId: category.id,
                                    })
                                  }
                                >
                                  <IconPlus size={16} />
                                  {t("menu.addItem")}
                                </Button>
                              </div>
                            ) : null}
                          </header>
                          {category.items.length === 0 ? (
                            <p className="muted" style={{ padding: "var(--s-4)" }}>
                              {t("menu.itemsEmpty")}
                            </p>
                          ) : (
                            <ul className="list-rows">
                              {category.items.map((item) => (
                                <li key={item.id} className="list-row">
                                  <div className="cluster">
                                    <span className="avatar avatar-sm" aria-hidden>
                                      {item.name.charAt(0)}
                                    </span>
                                    <div className="stack stack-sm" style={{ gap: 2 }}>
                                      <span className="cluster">
                                        <strong>{item.name}</strong>
                                        {!item.is_active ? (
                                          <Badge variant="neutral">
                                            {t("menu.hidden")}
                                          </Badge>
                                        ) : null}
                                        {item.source_key ? (
                                          <Badge variant="neutral">
                                            {t("menu.imported")}
                                          </Badge>
                                        ) : null}
                                        {item.manually_edited_at ? (
                                          <Badge variant="neutral">
                                            {t("menu.editedManually")}
                                          </Badge>
                                        ) : null}
                                      </span>
                                      {item.description ? (
                                        <span
                                          className="muted"
                                          style={{ fontSize: "0.85rem" }}
                                        >
                                          {item.description}
                                        </span>
                                      ) : null}
                                    </div>
                                  </div>
                                  <div className="cluster">
                                    {item.branch_item ? (
                                      <Badge
                                        variant={
                                          item.branch_item.is_available
                                            ? "success"
                                            : "warning"
                                        }
                                      >
                                        {formatMoney(
                                          item.branch_item.price,
                                          item.branch_item.currency,
                                          locale,
                                        )}
                                      </Badge>
                                    ) : (
                                      <span className="muted" style={{ fontSize: "0.82rem" }}>
                                        {t("menu.noPrice")}
                                      </span>
                                    )}
                                    {canManage ? (
                                      <>
                                        <Button
                                          variant="ghost"
                                          size="sm"
                                          onClick={() =>
                                            setItemModal({
                                              open: true,
                                              categoryId: category.id,
                                              item,
                                            })
                                          }
                                        >
                                          <IconEdit size={16} />
                                          {t("common.edit")}
                                        </Button>
                                        <Button
                                          variant="secondary"
                                          size="sm"
                                          onClick={() =>
                                            setPriceModal({ open: true, item })
                                          }
                                        >
                                          {t("menu.setPrice")}
                                        </Button>
                                      </>
                                    ) : null}
                                  </div>
                                </li>
                              ))}
                            </ul>
                          )}
                        </section>
                      ))}
                    </AsyncBoundary>
                  )}
                </CardBody>
              </Card>
            </div>
          )}
        </div>
      )}

      <MenuFormModal
        key={`menu-${menuModal.open ? "open" : "closed"}-${menuModal.menu?.id ?? "new"}`}
        storeId={storeId}
        branchId={branchId}
        state={menuModal}
        onClose={() => setMenuModal({ open: false })}
        onSaved={() => {
          setMenuModal({ open: false });
          menus.reload();
          if (selectedMenuId) catalog.reload();
        }}
      />

      <CategoryFormModal
        key={`category-${categoryModal.open ? "open" : "closed"}-${categoryModal.category?.id ?? "new"}`}
        storeId={storeId}
        branchId={branchId}
        menuId={selectedMenuId}
        state={categoryModal}
        onClose={() => setCategoryModal({ open: false })}
        onSaved={() => {
          setCategoryModal({ open: false });
          catalog.reload();
        }}
      />

      <ItemFormModal
        key={`item-${itemModal.open ? "open" : "closed"}-${itemModal.item?.id ?? "new"}`}
        storeId={storeId}
        branchId={branchId}
        state={itemModal}
        onClose={() => setItemModal({ open: false, categoryId: "" })}
        onSaved={() => {
          setItemModal({ open: false, categoryId: "" });
          catalog.reload();
        }}
      />

      <PriceModal
        key={`price-${priceModal.open ? "open" : "closed"}-${priceModal.item?.id ?? "new"}`}
        storeId={storeId}
        branchId={branchId}
        state={priceModal}
        onClose={() => setPriceModal({ open: false })}
        onSaved={() => {
          setPriceModal({ open: false });
          catalog.reload();
        }}
      />
    </div>
  );
}

/* --------------------------------------------------------------- menu modal */

function MenuFormModal({
  storeId,
  branchId,
  state,
  onClose,
  onSaved,
}: {
  storeId: string;
  branchId: string;
  state: { open: boolean; menu?: Menu };
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  const { notify } = useToast();
  const editing = state.menu;
  // Initialised from the record being edited; the parent remounts this form
  // with a fresh key whenever the modal opens, so no reset effect is needed.
  const [name, setName] = useState(editing?.name ?? "");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [sortOrder, setSortOrder] = useState(String(editing?.sort_order ?? 0));
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setNameError(t("common.required"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      if (editing) {
        await updateMenu(storeId, branchId, editing.id, {
          name: name.trim(),
          description: description.trim() || null,
          sort_order: Number(sortOrder) || 0,
          is_active: isActive,
        });
        notify("success", t("menu.updateSuccess"));
      } else {
        await createMenu(storeId, branchId, {
          name: name.trim(),
          description: description.trim() || null,
          sort_order: Number(sortOrder) || 0,
        });
        notify("success", t("menu.createSuccess"));
      }
      onSaved();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={state.open}
      title={editing ? t("common.edit") : t("menu.createTitle")}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" type="submit" form="menu-form" loading={submitting}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <form id="menu-form" className="stack" onSubmit={handleSubmit} noValidate>
        {error ? <Alert variant="error">{error}</Alert> : null}
        <Field
          label={t("menu.fieldName")}
          htmlFor="menu-name"
          required
          error={nameError ?? undefined}
        >
          <Input
            id="menu-name"
            value={name}
            invalid={Boolean(nameError)}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        <Field label={t("menu.fieldDescription")} htmlFor="menu-description">
          <Textarea
            id="menu-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
        <Field label={t("menu.fieldSort")} htmlFor="menu-sort">
          <Input
            id="menu-sort"
            type="number"
            min={0}
            dir="ltr"
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          />
        </Field>
        {editing ? (
          <Switch
            checked={isActive}
            label={isActive ? t("menu.visible") : t("menu.hidden")}
            onChange={setIsActive}
          />
        ) : null}
      </form>
    </Modal>
  );
}

/* ----------------------------------------------------------- category modal */

function CategoryFormModal({
  storeId,
  branchId,
  menuId,
  state,
  onClose,
  onSaved,
}: {
  storeId: string;
  branchId: string;
  menuId: string;
  state: { open: boolean; category?: Category };
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  const { notify } = useToast();
  const editing = state.category;
  const [name, setName] = useState(editing?.name ?? "");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [sortOrder, setSortOrder] = useState(String(editing?.sort_order ?? 0));
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setNameError(t("common.required"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      if (editing) {
        await updateCategory(storeId, branchId, editing.id, {
          name: name.trim(),
          description: description.trim() || null,
          sort_order: Number(sortOrder) || 0,
          is_active: isActive,
        });
        notify("success", t("menu.categoryUpdateSuccess"));
      } else {
        await createCategory(storeId, branchId, menuId, {
          name: name.trim(),
          description: description.trim() || null,
          sort_order: Number(sortOrder) || 0,
        });
        notify("success", t("menu.categorySuccess"));
      }
      onSaved();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={state.open}
      title={editing ? t("common.edit") : t("menu.categoryTitle")}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" type="submit" form="category-form" loading={submitting}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <form id="category-form" className="stack" onSubmit={handleSubmit} noValidate>
        {error ? <Alert variant="error">{error}</Alert> : null}
        <Field
          label={t("menu.categoryName")}
          htmlFor="category-name"
          required
          error={nameError ?? undefined}
        >
          <Input
            id="category-name"
            value={name}
            invalid={Boolean(nameError)}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        <Field label={t("menu.fieldDescription")} htmlFor="category-description">
          <Textarea
            id="category-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
        <Field label={t("menu.fieldSort")} htmlFor="category-sort">
          <Input
            id="category-sort"
            type="number"
            min={0}
            dir="ltr"
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          />
        </Field>
        {editing ? (
          <Switch
            checked={isActive}
            label={isActive ? t("menu.visible") : t("menu.hidden")}
            onChange={setIsActive}
          />
        ) : null}
      </form>
    </Modal>
  );
}

/* --------------------------------------------------------------- item modal */

function ItemFormModal({
  storeId,
  branchId,
  state,
  onClose,
  onSaved,
}: {
  storeId: string;
  branchId: string;
  state: { open: boolean; categoryId: string; item?: Item };
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  const { notify } = useToast();
  const editing = state.item;
  const [name, setName] = useState(editing?.name ?? "");
  const [description, setDescription] = useState(editing?.description ?? "");
  const [imageUrl, setImageUrl] = useState(editing?.image_url ?? "");
  const [sortOrder, setSortOrder] = useState(String(editing?.sort_order ?? 0));
  const [isActive, setIsActive] = useState(editing?.is_active ?? true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setNameError(t("common.required"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        image_url: imageUrl.trim() || null,
        sort_order: Number(sortOrder) || 0,
      };
      if (editing) {
        await updateItem(storeId, branchId, editing.id, {
          ...payload,
          is_active: isActive,
        });
        notify("success", t("menu.itemUpdateSuccess"));
      } else {
        await createItem(storeId, branchId, state.categoryId, payload);
        notify("success", t("menu.itemSuccess"));
      }
      onSaved();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={state.open}
      title={editing ? t("common.edit") : t("menu.itemTitle")}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" type="submit" form="item-form" loading={submitting}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <form id="item-form" className="stack" onSubmit={handleSubmit} noValidate>
        {error ? <Alert variant="error">{error}</Alert> : null}
        <Field
          label={t("menu.itemName")}
          htmlFor="item-name"
          required
          error={nameError ?? undefined}
        >
          <Input
            id="item-name"
            value={name}
            invalid={Boolean(nameError)}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        <Field label={t("menu.itemDescription")} htmlFor="item-description">
          <Textarea
            id="item-description"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
        <Field label={t("menu.itemImage")} htmlFor="item-image" hint={t("common.optional")}>
          <Input
            id="item-image"
            dir="ltr"
            inputMode="url"
            value={imageUrl}
            onChange={(event) => setImageUrl(event.target.value)}
          />
        </Field>
        <Field label={t("menu.fieldSort")} htmlFor="item-sort">
          <Input
            id="item-sort"
            type="number"
            min={0}
            dir="ltr"
            value={sortOrder}
            onChange={(event) => setSortOrder(event.target.value)}
          />
        </Field>
        {editing ? (
          <Switch
            checked={isActive}
            label={isActive ? t("common.active") : t("common.inactive")}
            onChange={setIsActive}
          />
        ) : null}
      </form>
    </Modal>
  );
}

/* -------------------------------------------------------------- price modal */

function PriceModal({
  storeId,
  branchId,
  state,
  onClose,
  onSaved,
}: {
  storeId: string;
  branchId: string;
  state: { open: boolean; item?: CatalogItem };
  onClose: () => void;
  onSaved: () => void;
}) {
  const { t } = useI18n();
  const { notify } = useToast();
  const item = state.item;
  const [price, setPrice] = useState(item?.branch_item?.price ?? "");
  const [currency, setCurrency] = useState(item?.branch_item?.currency ?? "JOD");
  const [isAvailable, setIsAvailable] = useState(
    item?.branch_item?.is_available ?? true,
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!item) return;
    const numeric = Number(price);
    if (!(numeric > 0) || !/^\d+(\.\d{1,3})?$/.test(price.trim())) {
      setError(t("menu.priceInvalid"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await setItemPrice(storeId, branchId, item.id, {
        price: price.trim(),
        currency,
        is_available: isAvailable,
      });
      notify("success", t("menu.priceSuccess"));
      onSaved();
    } catch (caught) {
      setError(caught instanceof ApiError ? t(errorMessageKey(caught)) : t("error.generic"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={state.open}
      title={t("menu.priceTitle")}
      onClose={onClose}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button variant="primary" type="submit" form="price-form" loading={submitting}>
            {t("common.save")}
          </Button>
        </>
      }
    >
      <form id="price-form" className="stack" onSubmit={handleSubmit} noValidate>
        {error ? <Alert variant="error">{error}</Alert> : null}
        {item ? (
          <p className="muted">
            {item.name}
            {item.description ? ` — ${item.description}` : ""}
          </p>
        ) : null}
        <div className="grid grid-2">
          <Field label={t("menu.price")} htmlFor="price-value" required>
            <Input
              id="price-value"
              dir="ltr"
              inputMode="decimal"
              value={price}
              invalid={Boolean(error)}
              onChange={(event) => setPrice(event.target.value)}
            />
          </Field>
          <Field label={t("menu.currency")} htmlFor="price-currency" required>
            <Select
              id="price-currency"
              dir="ltr"
              value={currency}
              onChange={(event) => setCurrency(event.target.value)}
            >
              {CURRENCIES.map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Switch
          checked={isAvailable}
          label={isAvailable ? t("menu.available") : t("menu.unavailable")}
          onChange={setIsAvailable}
        />
      </form>
    </Modal>
  );
}
