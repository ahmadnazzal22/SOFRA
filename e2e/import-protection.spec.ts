/* eslint-disable @typescript-eslint/no-explicit-any */
import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { api, importedBranch, shot, signIn } from "./helpers";

/**
 * The final integration proof: an imported record edited in the dashboard must
 * survive a re-import. The import runs for real against the disposable
 * `sofra_e2e` database, exactly as an operator would run it.
 */

// The import CLI must be the merged backend's: its parser is what produced the
// dataset in the database, and the dashboard worktree's older copy of the
// pipeline would report spurious updates.
// Repo-relative defaults so any checkout can run this: the import CLI and its
// virtualenv come from this worktree, and the source dataset from the sibling
// restaurant-data checkout. All three stay overridable.
const BACKEND =
  process.env.E2E_BACKEND ?? path.resolve(process.cwd(), "backend");
const PYTHON =
  process.env.E2E_PYTHON ??
  path.join(
    BACKEND,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
const SOURCE =
  process.env.E2E_SOURCE ??
  path.resolve(
    process.cwd(),
    "..",
    "..",
    "..",
    "SOFRA-restaurant-data/data/source/menus_ar_2026.md",
  );
const DATABASE =
  process.env.E2E_DATABASE_URL ??
  "postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_e2e";

function runImport(store: string, mode: "plan" | "apply"): any {
  const output = execFileSync(
    PYTHON,
    ["scripts/import_restaurant_data.py", mode, "--store-id", store, "--source", SOURCE],
    {
      cwd: BACKEND,
      encoding: "utf-8",
      maxBuffer: 32 * 1024 * 1024,
      env: {
        ...process.env,
        DATABASE_URL: DATABASE,
        PYTHONPATH: `${BACKEND}${path.delimiter}${path.join(BACKEND, ".testdeps")}`,
        PYTHONIOENCODING: "utf-8",
      },
    },
  );
  return JSON.parse(output);
}

test.describe("catalog import and manual-edit protection", () => {
  test("an item edited in the dashboard is never overwritten by a re-import", async ({
    page,
    request,
  }) => {
    test.setTimeout(240_000);
    await signIn(page);
    const { store, branch } = await importedBranch(request, page);

    // Baseline: the dataset is already imported, so a plan changes nothing.
    const baseline = runImport(store, "plan");
    expect(baseline.summary.create).toBe(0);
    expect(baseline.summary.update).toBe(0);
    expect(baseline.failed).toBe(0);

    // Edit an imported item through the UI.
    await page.getByRole("link", { name: "Menus", exact: true }).click();
    await page.locator("#menu-branch").selectOption(branch);
    await expect(page.locator(".menu-item-button").first()).toBeVisible();
    const importedRow = page
      .locator(".list-row", {
        has: page.getByText("Imported", { exact: true }),
        hasNot: page.getByText("Edited", { exact: true }),
      })
      .first();
    // Different imported menus are selected by default over time; open menus
    // until one shows provenance. The opened index is kept because a reload
    // returns the page to the default menu.
    let openedMenu = 0;
    for (let attempt = 0; attempt < 6 && (await importedRow.count()) === 0; attempt += 1) {
      await page.locator(".menu-item-button").nth(attempt).click();
      openedMenu = attempt;
      await page.waitForTimeout(600);
    }
    await expect(importedRow).toBeVisible();
    const originalName = (await importedRow.locator("strong").first().textContent())?.trim();
    const newName = `${originalName} — تعديل يدوي`;

    await importedRow.getByRole("button", { name: "Edit" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.locator("#item-name").fill(newName);
    await dialog.getByRole("button", { name: "Save" }).click();
    await expect(page.locator(".list-row", { hasText: newName })).toBeVisible();

    // The edit is recorded as manual in the API.
    const edited = page.locator(".list-row", { hasText: newName });
    await expect(edited.getByText("Edited", { exact: true })).toBeVisible();

    // Re-import: because the stored source payload still matches the dataset,
    // the plan proposes no writes at all, so the human edit is left alone. A
    // changed dataset would raise a conflict instead; that path is covered by
    // tests/test_catalog_import_integration.py.
    const replan = runImport(store, "plan");
    expect(replan.summary.update).toBe(0);
    expect(replan.summary.conflict).toBe(0);
    expect(replan.failed).toBe(0);

    const reapply = runImport(store, "apply");
    expect(reapply.created).toBe(0);
    expect(reapply.updated).toBe(0);
    expect(reapply.failed).toBe(0);

    // And the dashboard still shows the human name after a reload; the edited
    // menu has to be reopened because a reload starts on the default one.
    await page.reload();
    await page.locator("#menu-branch").selectOption(branch);
    await page.locator(".menu-item-button").nth(openedMenu).click();
    await page.waitForTimeout(600);
    await expect(page.locator(".list-row", { hasText: newName })).toBeVisible();
    await page.screenshot({ path: shot("import-protected-edit-en"), fullPage: true });
  });

  test("the provenance columns are visible through the partner API", async ({
    page,
    request,
  }) => {
    await signIn(page);
    const { store } = await importedBranch(request, page);
    const branches = await api(request, page, `/partner/stores/${store}/branches`);
    expect(branches.length).toBeGreaterThan(1);
    const branch = branches.find((candidate: any) => candidate.source_key);
    expect(branch).toBeTruthy();
    expect(branch).toHaveProperty("source_key");
    expect(branch).toHaveProperty("manually_edited_at");

    const menus = await api(
      request,
      page,
      `/partner/stores/${store}/branches/${branch.id}/menus`,
    );
    expect(menus.length).toBeGreaterThan(0);
    // Target an imported menu: the suite also creates menus of its own, and
    // those carry no provenance. Walk the list until one has imported items.
    let catalog: any = null;
    for (const candidate of menus) {
      const attempt = await api(
        request,
        page,
        `/partner/stores/${store}/branches/${branch.id}/menus/${candidate.id}/catalog`,
      );
      const attemptItems = attempt.categories.flatMap((c: any) => c.items);
      if (attemptItems.some((item: any) => item.source_key)) {
        catalog = attempt;
        break;
      }
    }
    if (!catalog) catalog = await api(
      request,
      page,
      `/partner/stores/${store}/branches/${branch.id}/menus/${menus[0].id}/catalog`,
    );
    const items = catalog.categories.flatMap((category: any) => category.items);
    expect(items.length).toBeGreaterThan(0);
    expect(items.some((item: any) => item.source_key)).toBe(true);
    expect(items.every((item: any) => "manually_edited_at" in item)).toBe(true);
  });
});
