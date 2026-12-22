import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import { Checkbox, Spinner, StatusBadge, cn } from "../../components/ui";
import { docTypeLabel } from "../../lib/domain";
import { fmtDate, fmtMoney } from "../../lib/format";
import type { DocumentSort, DocumentSummary } from "../../types";
import {
  DEFAULT_OVERSCAN,
  VIRTUALIZE_AFTER,
  VIRTUAL_ROW_HEIGHT,
  ariaSortFor,
  computeVirtualWindow,
  documentRowIdentity,
  pageCountText,
  type SortOrder,
} from "./helpers";
import { RowActionsMenu } from "./RowActionsMenu";

export interface DocumentsTableProps {
  rows: DocumentSummary[];
  sort: DocumentSort;
  order: SortOrder;
  onSort: (column: DocumentSort) => void;
  selectedIds: ReadonlySet<string>;
  onToggleRow: (id: string, selected: boolean) => void;
  onToggleAll: (selected: boolean) => void;
  pendingIds: ReadonlySet<string>;
  onReprocess: (doc: DocumentSummary) => void;
  onDelete: (doc: DocumentSummary) => void;
  /** True below the md breakpoint: render stacked cards instead of the table. */
  narrow: boolean;
}

const COLUMN_COUNT = 9;
const CHECKBOX_LABEL_CLASS =
  "inline-flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center";

interface SortHeaderProps {
  label: string;
  column: DocumentSort;
  sort: DocumentSort;
  order: SortOrder;
  onSort: (column: DocumentSort) => void;
  align?: "left" | "right";
}

function SortHeader({ label, column, sort, order, onSort, align = "left" }: SortHeaderProps) {
  const active = sort === column;
  const ariaSort = ariaSortFor({ sort, order }, column);
  return (
    <th
      scope="col"
      aria-sort={ariaSort}
      className={cn(
        "whitespace-nowrap bg-raised px-2 py-2.5 text-[0.8125rem] font-semibold text-muted",
        align === "right" ? "text-right" : "text-left",
      )}
    >
      <button
        type="button"
        data-testid="documents-sort"
        data-sort-key={column}
        onClick={() => onSort(column)}
        className={cn(
          "inline-flex min-h-6 items-center gap-1 rounded-md px-0.5 text-[0.8125rem] font-semibold transition-colors hover:text-text",
          align === "right" && "justify-end",
          active && "text-text",
        )}
      >
        <span>{label}</span>
        {active ? (
          order === "asc" ? (
            <ArrowUp aria-hidden="true" className="h-3.5 w-3.5 text-accent" />
          ) : (
            <ArrowDown aria-hidden="true" className="h-3.5 w-3.5 text-accent" />
          )
        ) : (
          <ChevronsUpDown aria-hidden="true" className="h-3.5 w-3.5 text-muted" />
        )}
      </button>
    </th>
  );
}

/**
 * Documents table (desktop) + stacked cards (narrow screens). When a page has
 * more than VIRTUALIZE_AFTER rows, desktop rows render through a fixed-height
 * scroll container and computeVirtualWindow keeps the DOM small.
 */
export function DocumentsTable({
  rows,
  sort,
  order,
  onSort,
  selectedIds,
  onToggleRow,
  onToggleAll,
  pendingIds,
  onReprocess,
  onDelete,
  narrow,
}: DocumentsTableProps) {
  const virtual = !narrow && rows.length > VIRTUALIZE_AFTER;
  const scrollRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(480);

  // Reset to the top whenever the page/filter result set changes.
  useEffect(() => {
    setScrollTop(0);
    if (scrollRef.current) scrollRef.current.scrollTop = 0;
  }, [rows]);

  useEffect(() => {
    if (!virtual) return;
    const node = scrollRef.current;
    if (!node) return;
    const measure = () => setViewportHeight(node.clientHeight || 480);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, [virtual]);

  const selectedOnPage = rows.reduce((count, doc) => count + (selectedIds.has(doc.id) ? 1 : 0), 0);
  const allSelected = rows.length > 0 && selectedOnPage === rows.length;
  const someSelected = selectedOnPage > 0 && !allSelected;

  const virtualWindow = virtual
    ? computeVirtualWindow({
        count: rows.length,
        rowHeight: VIRTUAL_ROW_HEIGHT,
        viewportHeight,
        scrollTop,
        overscan: DEFAULT_OVERSCAN,
      })
    : null;
  const renderedRows = virtualWindow ? rows.slice(virtualWindow.start, virtualWindow.end) : rows;

  const selectionControl = (
    <label className={CHECKBOX_LABEL_CLASS}>
      <Checkbox
        data-testid="documents-select-all"
        aria-label="Select all documents on this page"
        checked={allSelected}
        indeterminate={someSelected}
        onChange={(event) => onToggleAll(event.target.checked)}
      />
    </label>
  );

  if (narrow) {
    return (
      <div data-testid="documents-table" className="space-y-3">
        <div className="flex items-center justify-between gap-2 rounded-xl border border-border bg-surface px-3 py-2 shadow-xs">
          <Checkbox
            data-testid="documents-select-all"
            label="Select all on this page"
            checked={allSelected}
            indeterminate={someSelected}
            onChange={(event) => onToggleAll(event.target.checked)}
          />
          <span className="text-xs text-muted">{rows.length} on this page</span>
        </div>
        <ul className="space-y-3">
          {rows.map((doc) => {
            const selected = selectedIds.has(doc.id);
            const pending = pendingIds.has(doc.id);
            const identity = documentRowIdentity(doc);
            return (
              <li
                key={doc.id}
                data-testid="documents-row"
                data-document-id={doc.id}
                className={cn(
                  "rounded-xl border border-border bg-surface p-4 shadow-xs",
                  selected && "border-accent/50 bg-accent-soft/50",
                )}
              >
                <div className="flex items-start gap-3">
                  <label className={cn(CHECKBOX_LABEL_CLASS, "mt-0.5")}>
                    <Checkbox
                      data-testid="documents-select-row"
                      aria-label={`Select ${doc.filename}`}
                      checked={selected}
                      onChange={(event) => onToggleRow(doc.id, event.target.checked)}
                    />
                  </label>
                  <div className="min-w-0 flex-1">
                    <Link
                      to={`/documents/${doc.id}`}
                      className="group block min-w-0 no-underline"
                    >
                      <span
                        className="block truncate text-sm font-medium leading-5 text-text group-hover:text-accent group-hover:underline"
                        title={identity.primary}
                      >
                        {identity.primary}
                      </span>
                      {identity.invoiceNumber ? (
                        <span className="mt-0.5 block break-words text-sm leading-5 text-text">
                          {identity.invoiceNumber}
                        </span>
                      ) : null}
                      {identity.filename && identity.filename !== identity.primary ? (
                        <span
                          className="mt-0.5 block truncate text-xs leading-4 text-muted"
                          title={identity.filename}
                        >
                          {identity.filename}
                        </span>
                      ) : null}
                    </Link>

                    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                      <span className="whitespace-nowrap font-semibold tabular text-text">
                        {fmtMoney(doc.total, doc.currency)}
                      </span>
                      <span className="whitespace-nowrap text-muted">
                        Invoice date {fmtDate(doc.invoice_date)}
                      </span>
                      <span className="whitespace-nowrap text-muted">
                        {docTypeLabel(doc.doc_type)}
                      </span>
                      <span className="whitespace-nowrap text-muted">
                        Created {fmtDate(doc.created_at)}
                      </span>
                    </div>

                    <div className="mt-2">
                      <StatusBadge
                        status={doc.status}
                        reviewStatus={doc.review_status}
                        needsReview={doc.needs_review}
                        isNearDuplicate={doc.is_near_duplicate}
                      />
                    </div>

                    <div className="mt-3 flex items-center gap-1.5">
                      <Link
                        to={`/documents/${doc.id}`}
                        aria-label={`Open ${doc.filename}`}
                        className="inline-flex h-8 min-w-8 items-center justify-center rounded-lg border border-control bg-surface px-2.5 text-sm font-medium text-text no-underline shadow-xs transition-colors hover:bg-raised"
                      >
                        Open
                      </Link>
                      {pending ? <Spinner size="sm" /> : null}
                      <RowActionsMenu
                        filename={doc.filename}
                        pending={pending}
                        onReprocess={() => onReprocess(doc)}
                        onDelete={() => onDelete(doc)}
                      />
                    </div>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  const tableHead = (
    <thead className={cn(virtual && "sticky top-0 z-10")}>
      <tr className="bg-raised">
        <th scope="col" className="w-12 bg-raised px-2 py-2.5 text-left">
          {selectionControl}
        </th>
        <SortHeader label="Document" column="supplier_name" sort={sort} order={order} onSort={onSort} />
        <SortHeader label="Status" column="status" sort={sort} order={order} onSort={onSort} />
        <th
          scope="col"
          className="whitespace-nowrap bg-raised px-2 py-2.5 text-left text-[0.8125rem] font-semibold text-muted"
        >
          Type
        </th>
        <SortHeader label="Invoice date" column="invoice_date" sort={sort} order={order} onSort={onSort} />
        <SortHeader label="Total (incl. tax)" column="total" sort={sort} order={order} onSort={onSort} align="right" />
        <th
          scope="col"
          className="whitespace-nowrap bg-raised px-2 py-2.5 text-right text-[0.8125rem] font-semibold text-muted"
        >
          Pages
        </th>
        <SortHeader label="Created" column="created_at" sort={sort} order={order} onSort={onSort} />
        <th scope="col" className="w-px whitespace-nowrap bg-raised py-2.5 pl-2 pr-3 text-right">
          <span className="sr-only">Actions</span>
        </th>
      </tr>
    </thead>
  );

  const renderRow = (doc: DocumentSummary) => {
    const selected = selectedIds.has(doc.id);
    const pending = pendingIds.has(doc.id);
    const identity = documentRowIdentity(doc);
    return (
      <tr
        key={doc.id}
        data-testid="documents-row"
        data-document-id={doc.id}
        className={cn("h-14 transition-colors hover:bg-raised/60", selected && "bg-accent-soft/50")}
      >
        <td className="border-b border-border px-2 py-1.5 align-middle">
          <label className={CHECKBOX_LABEL_CLASS}>
            <Checkbox
              data-testid="documents-select-row"
              aria-label={`Select ${doc.filename}`}
              checked={selected}
              onChange={(event) => onToggleRow(doc.id, event.target.checked)}
            />
          </label>
        </td>
        <td className="border-b border-border max-w-[15rem] px-2 py-1.5 align-middle">
          <Link
            to={`/documents/${doc.id}`}
            className="group flex min-w-0 flex-col gap-0.5 no-underline"
          >
            <span
              className="truncate text-sm font-medium leading-5 text-text group-hover:text-accent group-hover:underline"
              title={identity.primary}
            >
              {identity.primary}
            </span>
            {identity.invoiceNumber ||
            (identity.filename && identity.filename !== identity.primary) ? (
              <span className="flex min-w-0 items-center gap-1.5 text-xs leading-4 text-muted">
                {identity.invoiceNumber ? (
                  <span className="shrink-0 whitespace-nowrap text-[0.8125rem] text-text">
                    {identity.invoiceNumber}
                  </span>
                ) : null}
                {identity.invoiceNumber &&
                identity.filename &&
                identity.filename !== identity.primary ? (
                  <span aria-hidden="true">·</span>
                ) : null}
                {identity.filename && identity.filename !== identity.primary ? (
                  <span className="min-w-0 truncate" title={identity.filename}>
                    {identity.filename}
                  </span>
                ) : null}
              </span>
            ) : null}
          </Link>
        </td>
        <td className="border-b border-border px-2 py-1.5 align-middle">
          <StatusBadge
            status={doc.status}
            reviewStatus={doc.review_status}
            needsReview={doc.needs_review}
            isNearDuplicate={doc.is_near_duplicate}
          />
        </td>
        <td className="border-b border-border whitespace-nowrap px-2 py-1.5 align-middle text-sm text-text">
          {docTypeLabel(doc.doc_type)}
        </td>
        <td className="border-b border-border whitespace-nowrap px-2 py-1.5 align-middle text-sm tabular text-text">
          {fmtDate(doc.invoice_date)}
        </td>
        <td className="border-b border-border whitespace-nowrap px-2 py-1.5 text-right align-middle text-sm font-medium tabular text-text">
          {fmtMoney(doc.total, doc.currency)}
        </td>
        <td className="border-b border-border whitespace-nowrap px-2 py-1.5 text-right align-middle text-sm tabular text-text">
          {pageCountText(doc)}
        </td>
        <td className="border-b border-border whitespace-nowrap px-2 py-1.5 align-middle text-sm tabular text-text">
          {fmtDate(doc.created_at)}
        </td>
        <td className="w-px whitespace-nowrap border-b border-border py-1.5 pl-2 pr-3 align-middle">
          <div className="flex items-center justify-end gap-1.5">
            {pending ? <Spinner size="sm" /> : null}
            <Link
              to={`/documents/${doc.id}`}
              aria-label={`Open ${doc.filename}`}
              className="inline-flex h-8 min-w-8 shrink-0 items-center justify-center rounded-lg px-2 text-sm font-medium"
            >
              Open
            </Link>
            <RowActionsMenu
              filename={doc.filename}
              pending={pending}
              onReprocess={() => onReprocess(doc)}
              onDelete={() => onDelete(doc)}
            />
          </div>
        </td>
      </tr>
    );
  };

  const table = (
    <table
      data-testid="documents-table"
      className="w-full border-separate border-spacing-0"
    >
      <caption className="sr-only">Documents</caption>
      {tableHead}
      <tbody>
        {virtualWindow && virtualWindow.paddingTop > 0 ? (
          <tr aria-hidden="true">
            <td colSpan={COLUMN_COUNT} style={{ height: virtualWindow.paddingTop, padding: 0, border: 0 }} />
          </tr>
        ) : null}
        {renderedRows.map(renderRow)}
        {virtualWindow && virtualWindow.paddingBottom > 0 ? (
          <tr aria-hidden="true">
            <td colSpan={COLUMN_COUNT} style={{ height: virtualWindow.paddingBottom, padding: 0, border: 0 }} />
          </tr>
        ) : null}
      </tbody>
    </table>
  );

  if (virtual) {
    return (
      <div className="overflow-x-auto rounded-xl border border-border bg-surface shadow-xs">
        <div
          ref={scrollRef}
          data-testid="documents-table-scroll"
          onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
          className="scrollbar-thin max-h-[60vh] overflow-y-auto"
        >
          {table}
        </div>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-surface shadow-xs">
      {table}
    </div>
  );
}
