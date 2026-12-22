import { useEffect, useRef, useState } from "react";
import { ChevronDown, SlidersHorizontal, X } from "lucide-react";
import { Badge, Field, Input, Select, cn } from "../../components/ui";
import { RULE_LABELS } from "../../lib/domain";
import { DATE_FILTER_HINT, DateFilterInput } from "../search/DateFilterInput";
import {
  DOCUMENT_STATUS_OPTIONS,
  DOCUMENT_TYPE_OPTIONS,
  activeFilterChips,
  countActiveFilters,
  type DocumentsQueryState,
  type FilterKey,
  type FilterPatch,
} from "./helpers";

export interface FilterPanelProps {
  state: DocumentsQueryState;
  onChange: (patch: FilterPatch) => void;
  onClearAll: () => void;
  onClearFilter: (key: FilterKey) => void;
}

const PANEL_ID = "documents-filters-panel";

/**
 * Collapsible filter panel directly above the documents table (RESEARCH.md §3).
 * Every control has a visible label; the toggle shows the active-filter count,
 * and active filters stay visible as removable chips even when collapsed.
 */
export function FilterPanel({ state, onChange, onClearAll, onClearFilter }: FilterPanelProps) {
  const activeCount = countActiveFilters(state);
  const chips = activeFilterChips(state);
  const [open, setOpen] = useState<boolean>(() => activeCount > 0);
  const previousCount = useRef(activeCount);

  // Auto-open when a filter becomes active from outside (deep link, clear/reset).
  useEffect(() => {
    if (previousCount.current === 0 && activeCount > 0) setOpen(true);
    previousCount.current = activeCount;
  }, [activeCount]);

  return (
    <div className="rounded-xl border border-border bg-surface shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          data-testid="documents-filter-toggle"
          aria-expanded={open}
          aria-controls={PANEL_ID}
          onClick={() => setOpen((value) => !value)}
          className="inline-flex min-h-9 items-center gap-2 rounded-lg px-2 text-sm font-medium text-text transition-colors hover:bg-raised"
        >
          <SlidersHorizontal aria-hidden="true" className="h-4 w-4 text-muted" />
          <span>Filters</span>
          {activeCount > 0 ? (
            <Badge tone="accent">{activeCount} active</Badge>
          ) : (
            <span className="text-xs font-normal text-muted">None applied</span>
          )}
          <ChevronDown
            aria-hidden="true"
            className={cn("h-4 w-4 text-muted transition-transform duration-150", open && "rotate-180")}
          />
        </button>
        {chips.length > 0 ? (
          <span className="pr-1 text-xs text-muted">
            {chips.length === 1 ? "1 filter applied" : `${chips.length} filters applied`}
          </span>
        ) : null}
      </div>

      {open ? (
        <div id={PANEL_ID} className="border-t border-border px-4 pb-4 pt-3.5">
          <div className="grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            <Field label="Status">
              <Select
                data-testid="filter-status"
                value={state.status}
                onChange={(event) => onChange({ status: event.target.value })}
              >
                <option value="">All statuses</option>
                {DOCUMENT_STATUS_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Type">
              <Select
                data-testid="filter-doc-type"
                value={state.doc_type}
                onChange={(event) => onChange({ doc_type: event.target.value })}
              >
                <option value="">All types</option>
                {DOCUMENT_TYPE_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Needs review">
              <Select
                data-testid="filter-needs-review"
                value={state.needs_review}
                onChange={(event) => onChange({ needs_review: event.target.value })}
              >
                <option value="">Any review state</option>
                <option value="true">Needs review</option>
                <option value="false">Not needing review</option>
              </Select>
            </Field>

            <Field label="Open findings">
              <Select
                data-testid="filter-has-findings"
                value={state.has_findings}
                onChange={(event) => onChange({ has_findings: event.target.value })}
              >
                <option value="">Any findings</option>
                <option value="true">With open findings</option>
                <option value="false">Without open findings</option>
              </Select>
            </Field>

            <Field label="Supplier">
              <Input
                data-testid="filter-supplier"
                type="search"
                placeholder="e.g. Acme"
                value={state.supplier}
                onChange={(event) => onChange({ supplier: event.target.value })}
              />
            </Field>

            <Field label="Currency">
              <Input
                data-testid="filter-currency"
                placeholder="e.g. USD"
                maxLength={3}
                autoCapitalize="characters"
                autoComplete="off"
                value={state.currency}
                onChange={(event) => onChange({ currency: event.target.value })}
              />
            </Field>

            <Field label="Validation rule">
              <Select
                data-testid="filter-validation-rule"
                value={state.validation_rule}
                onChange={(event) => onChange({ validation_rule: event.target.value })}
              >
                <option value="">Any rule</option>
                {Object.entries(RULE_LABELS).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </Select>
            </Field>

            <Field label="Batch">
              <Input
                data-testid="filter-batch"
                type="search"
                placeholder="Batch UUID"
                autoComplete="off"
                value={state.batch_id}
                onChange={(event) => onChange({ batch_id: event.target.value })}
              />
            </Field>

            <Field label="Invoice date from" hint={DATE_FILTER_HINT}>
              {(controlProps) => (
                <DateFilterInput
                  {...controlProps}
                  data-testid="filter-invoice-date-from"
                  value={state.invoice_date_from}
                  onCommit={(value) => onChange({ invoice_date_from: value })}
                />
              )}
            </Field>

            <Field label="Invoice date to" hint={DATE_FILTER_HINT}>
              {(controlProps) => (
                <DateFilterInput
                  {...controlProps}
                  data-testid="filter-invoice-date-to"
                  value={state.invoice_date_to}
                  onCommit={(value) => onChange({ invoice_date_to: value })}
                />
              )}
            </Field>

            <Field label="Total min">
              <Input
                data-testid="filter-total-min"
                type="number"
                inputMode="decimal"
                step="0.01"
                placeholder="0.00"
                value={state.total_min}
                onChange={(event) => onChange({ total_min: event.target.value })}
              />
            </Field>

            <Field label="Total max">
              <Input
                data-testid="filter-total-max"
                type="number"
                inputMode="decimal"
                step="0.01"
                placeholder="0.00"
                value={state.total_max}
                onChange={(event) => onChange({ total_max: event.target.value })}
              />
            </Field>

            <Field label="Uploaded from" hint={DATE_FILTER_HINT}>
              {(controlProps) => (
                <DateFilterInput
                  {...controlProps}
                  data-testid="filter-created-from"
                  value={state.created_from}
                  onCommit={(value) => onChange({ created_from: value })}
                />
              )}
            </Field>

            <Field label="Uploaded to" hint={DATE_FILTER_HINT}>
              {(controlProps) => (
                <DateFilterInput
                  {...controlProps}
                  data-testid="filter-created-to"
                  value={state.created_to}
                  onCommit={(value) => onChange({ created_to: value })}
                />
              )}
            </Field>
          </div>
        </div>
      ) : null}

      {chips.length > 0 ? (
        <div
          role="group"
          aria-label="Active filters"
          className="flex flex-wrap items-center gap-1.5 border-t border-border px-4 py-2.5"
        >
          {chips.map((chip) => (
            <span
              key={chip.key}
              className="inline-flex items-center gap-1 rounded-full border border-border bg-raised py-0.5 pl-2.5 pr-0.5 text-xs leading-5 text-text"
            >
              <span>
                <span className="font-medium">{chip.label}:</span> {chip.value}
              </span>
              <button
                type="button"
                aria-label={`Remove filter ${chip.label}: ${chip.value}`}
                onClick={() => onClearFilter(chip.key)}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full text-muted transition-colors hover:bg-surface hover:text-text"
              >
                <X aria-hidden="true" className="h-3.5 w-3.5" />
              </button>
            </span>
          ))}
          <button
            type="button"
            data-testid="documents-chips-clear"
            onClick={onClearAll}
            className="ml-1 inline-flex min-h-6 items-center rounded-md px-1.5 text-xs font-semibold text-accent underline underline-offset-2 hover:decoration-2"
          >
            Clear all
          </button>
        </div>
      ) : null}
    </div>
  );
}
