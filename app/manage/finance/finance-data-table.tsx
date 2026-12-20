"use client";

import {
  columnFilteringFeature,
  createColumnHelper,
  createFilteredRowModel,
  createPaginatedRowModel,
  createSortedRowModel,
  filterFn_includesString,
  globalFilteringFeature,
  rowPaginationFeature,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_text,
  tableFeatures,
  useTable,
  type ColumnDef,
  type RowData,
} from "@tanstack/react-table";
import { useState, type ReactNode } from "react";

import s from "./finance-command-center.module.css";

// Features and helper factories are module-scoped: TanStack v9 needs stable
// inputs so row models are not rebuilt on every React render.
export const financeFeatures = tableFeatures({
  columnFilteringFeature,
  globalFilteringFeature,
  filteredRowModel: createFilteredRowModel(),
  filterFns: { includesString: filterFn_includesString },
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { text: sortFn_text, alphanumeric: sortFn_alphanumeric },
  rowPaginationFeature,
  paginatedRowModel: createPaginatedRowModel(),
});

type Features = typeof financeFeatures;

export function financeColumnHelper<TData extends RowData>() {
  return createColumnHelper<Features, TData>();
}

type FinanceDataTableProps<TData extends RowData> = {
  caption: string;
  columns: ReadonlyArray<ColumnDef<Features, TData>>;
  data: TData[];
  getRowId: (row: TData) => string;
  renderDetails: (row: TData) => ReactNode;
  searchPlaceholder?: string;
  pageSize?: number;
};

export default function FinanceDataTable<TData extends RowData>({
  caption,
  columns,
  data,
  getRowId,
  renderDetails,
  searchPlaceholder = "بحث في السجلات",
  pageSize = 10,
}: FinanceDataTableProps<TData>) {
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const table = useTable({
    features: financeFeatures,
    columns,
    data,
    getRowId,
    initialState: { pagination: { pageIndex: 0, pageSize } },
    globalFilterFn: "includesString",
    enableSortingRemoval: true,
    autoResetPageIndex: true,
  });

  const selectedRow =
    selectedId === null ? null : (data.find((row) => getRowId(row) === selectedId) ?? null);
  const rowCount = table.getRowCount();
  const pageCount = Math.max(table.getPageCount(), 1);
  const searchValue = table.state.globalFilter == null ? "" : String(table.state.globalFilter);

  return (
    <div className={s.dataTable}>
      <div className={s.tableToolbar}>
        <label className={s.tableSearch}>
          <span>{searchPlaceholder}</span>
          <input
            type="search"
            value={searchValue}
            onChange={(event) => {
              table.setGlobalFilter(event.target.value);
              table.setPageIndex(0);
            }}
          />
        </label>
        <span className={s.tableCount}>{rowCount} سجل</span>
      </div>

      <div className={s.tableScroll}>
        <table className={s.table}>
          <caption className={s.srOnly}>{caption}</caption>
          <thead>
            {table.getHeaderGroups().map((group) => (
              <tr key={group.id}>
                <th scope="col">التفاصيل</th>
                {group.headers.map((header) => {
                  const canSort = header.column.getCanSort();
                  const sorted = header.column.getIsSorted();
                  const ariaSort =
                    sorted === "asc"
                      ? "ascending"
                      : sorted === "desc"
                        ? "descending"
                        : "none";
                  return (
                    <th key={header.id} scope="col" aria-sort={canSort ? ariaSort : undefined}>
                      {header.isPlaceholder ? null : canSort ? (
                        <button
                          className={s.sortButton}
                          type="button"
                          onClick={() => header.column.toggleSorting()}
                        >
                          <table.FlexRender header={header} />
                          <span aria-hidden="true">
                            {sorted === "asc" ? " ▲" : sorted === "desc" ? " ▼" : " ↕"}
                          </span>
                        </button>
                      ) : (
                        <table.FlexRender header={header} />
                      )}
                    </th>
                  );
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.length === 0 ? (
              <tr>
                <td colSpan={(table.getHeaderGroups()[0]?.headers.length ?? 0) + 1}>
                  <span className={s.empty}>لا توجد سجلات مطابقة.</span>
                </td>
              </tr>
            ) : (
              table.getRowModel().rows.map((row) => {
                const id = getRowId(row.original);
                return (
                  <tr key={row.id} className={selectedId === id ? s.selectedRow : undefined}>
                    <td>
                      <button
                        className={s.detailButton}
                        type="button"
                        aria-expanded={selectedId === id}
                        onClick={() => setSelectedId((current) => (current === id ? null : id))}
                      >
                        {selectedId === id ? "إخفاء" : "عرض"}
                      </button>
                    </td>
                    {row.getAllCells().map((cell) => (
                      <td key={cell.id}>
                        <table.FlexRender cell={cell} />
                      </td>
                    ))}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className={s.pagination}>
        <button
          type="button"
          onClick={() => table.previousPage()}
          disabled={!table.getCanPreviousPage()}
        >
          السابق
        </button>
        <span>
          صفحة {Math.min(table.state.pagination.pageIndex + 1, pageCount)} من {pageCount}
        </span>
        <button type="button" onClick={() => table.nextPage()} disabled={!table.getCanNextPage()}>
          التالي
        </button>
        <label className={s.pageSize}>
          <span>صفوف</span>
          <select
            value={table.state.pagination.pageSize}
            onChange={(event) => table.setPageSize(Number(event.target.value))}
          >
            {[10, 25, 50].map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>
      </div>

      {selectedRow && (
        <div className={s.detailPanel} role="region" aria-label="تفاصيل السجل المحدد">
          <div className={s.detailHead}>
            <strong>تفاصيل السجل</strong>
            <button type="button" onClick={() => setSelectedId(null)}>
              إغلاق
            </button>
          </div>
          {renderDetails(selectedRow)}
        </div>
      )}
    </div>
  );
}
