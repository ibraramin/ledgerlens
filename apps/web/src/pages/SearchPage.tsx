import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery } from "@tanstack/react-query";
import {
  ChevronDown,
  ChevronUp,
  Info,
  Search,
  SearchX,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useApi } from "../data/DataContext";
import { IS_DEMO } from "../data/mode";
import { errorMessage } from "../lib/api-error";
import { docTypeLabel, searchModeLabel } from "../lib/domain";
import { fmtDate, fmtDurationMs, fmtMoney, splitHighlight } from "../lib/format";
import {
  Badge,
  Button,
  Card,
  CardContent,
  Checkbox,
  EmptyState,
  ErrorState,
  Field,
  Input,
  PageHeader,
  Select,
  Skeleton,
  StatusBadge,
  cn,
} from "../components/ui";
import type { SearchItem } from "../types";
import {
  DOC_TYPE_OPTIONS,
  EMPTY_SEARCH_FILTERS,
  EXAMPLE_QUERIES,
  RULE_OPTIONS,
  SEARCH_MODE_OPTIONS,
  STATUS_OPTIONS,
  activeFilterCount,
  breakdownEntries,
  buildSearchParams,
  filterChips,
  isUuid,
  parseSearchUrl,
  queryTerms,
  resultCountLabel,
  serializeSearchUrl,
  type SearchFilterState,
  type SearchUrlState,
} from "./search/helpers";

const FILTERS_PANEL_ID = "search-filters-panel";

export default function SearchPage() {
  const api = useApi();
  const [searchParams, setSearchParams] = useSearchParams();

  const urlState = useMemo(() => parseSearchUrl(searchParams), [searchParams]);
  // Demo mode never fakes reranking: the checkbox is disabled and rerank stays off.
  const state = useMemo<SearchUrlState>(
    () => (IS_DEMO ? { ...urlState, rerank: false } : urlState),
    [urlState],
  );

  const commitState = useCallback(
    (next: SearchUrlState) => {
      const safe = IS_DEMO ? { ...next, rerank: false } : next;
      setSearchParams(serializeSearchUrl(safe), { replace: true });
    },
    [setSearchParams],
  );

  const [draftQ, setDraftQ] = useState(state.q);
  const [inputError, setInputError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);

  useEffect(() => {
    setDraftQ(state.q);
  }, [state.q]);

  const batchValue = state.filters.batch_id.trim();
  const batchInvalid = batchValue.length > 0 && !isUuid(batchValue);
  const batchError = batchInvalid
    ? "Enter a batch ID in UUID format, like 123e4567-e89b-12d3-a456-426614174000."
    : undefined;

  useEffect(() => {
    if (batchInvalid) setFiltersOpen(true);
  }, [batchInvalid]);

  const committedQuery = state.q.trim();
  const hasQuery = committedQuery.length > 0;
  const activeCount = activeFilterCount(state.filters);
  const chips = useMemo(() => filterChips(state.filters), [state.filters]);

  const baseParams = useMemo(() => buildSearchParams(state), [state]);

  const queryEnabled = hasQuery && !batchInvalid;

  const searchQuery = useInfiniteQuery({
    queryKey: ["search", baseParams] as const,
    queryFn: ({ pageParam }) => api.searchDocuments({ ...baseParams, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor ?? undefined,
    enabled: queryEnabled,
  });

  const firstPage = searchQuery.data?.pages[0];
  const items = useMemo(
    () => (searchQuery.data ? searchQuery.data.pages.flatMap((page) => page.items) : []),
    [searchQuery.data],
  );

  const hasBatchProblem = hasQuery && batchInvalid;
  const isInitialLoading = queryEnabled && searchQuery.isPending;
  const isSearching =
    queryEnabled && searchQuery.isFetching && !searchQuery.isFetchingNextPage;
  const isError = queryEnabled && searchQuery.isError;
  const isEmpty = queryEnabled && searchQuery.isSuccess && items.length === 0;

  function submitQuery(raw: string) {
    const trimmed = raw.trim();
    if (!trimmed) {
      setInputError("Enter a search term, like “office supplies invoice”.");
      return;
    }
    setInputError(null);
    if (batchInvalid) {
      setFiltersOpen(true);
      return;
    }
    if (trimmed === state.q.trim()) {
      if (queryEnabled) void searchQuery.refetch();
      return;
    }
    commitState({ ...state, q: trimmed });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submitQuery(draftQ);
  }

  function runExample(example: string) {
    setDraftQ(example);
    setInputError(null);
    if (example === state.q.trim()) {
      if (queryEnabled) void searchQuery.refetch();
      return;
    }
    commitState({ ...state, q: example });
  }

  function updateFilters(patch: Partial<SearchFilterState>) {
    commitState({ ...state, filters: { ...state.filters, ...patch } });
  }

  function removeFilter(key: keyof SearchFilterState) {
    updateFilters({ [key]: "" } as Partial<SearchFilterState>);
  }

  function clearFilters() {
    commitState({ ...state, filters: { ...EMPTY_SEARCH_FILTERS } });
  }

  return (
    <div data-testid="search-page" className="space-y-5">
      <PageHeader
        title="Search"
        description="Find documents by exact terms, meaning, or both."
      />

      <Card>
        <CardContent className="space-y-5">
          <form
            onSubmit={handleSubmit}
            noValidate
            className="flex flex-col gap-3 sm:flex-row sm:items-start"
            aria-label="Search documents"
          >
            <Field
              id="search-q"
              label="Search documents"
              error={inputError ?? undefined}
              className="min-w-0 flex-1"
            >
              <Input
                data-testid="search-input"
                type="search"
                name="q"
                placeholder="e.g. office supplies invoice"
                leadingIcon={<Search />}
                autoComplete="off"
                enterKeyHint="search"
                value={draftQ}
                onChange={(event) => {
                  setDraftQ(event.target.value);
                  if (inputError) setInputError(null);
                }}
              />
            </Field>
            <div className="sm:pt-[26px]">
              <Button
                type="submit"
                data-testid="search-submit"
                loading={isSearching}
                loadingLabel="Searching…"
                leftIcon={<Search />}
                className="w-full sm:w-auto"
              >
                Search documents
              </Button>
            </div>
          </form>

          <div className="space-y-4">
            <div
              role="radiogroup"
              aria-label="Search mode"
              className="grid gap-2 sm:grid-cols-3"
            >
              {SEARCH_MODE_OPTIONS.map((option) => {
                const selected = state.mode === option.value;
                return (
                  <label
                    key={option.value}
                    className={cn(
                      "flex min-h-[3.25rem] cursor-pointer items-start gap-2.5 rounded-lg border p-3 text-sm transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus",
                      selected
                        ? "border-accent bg-accent-soft"
                        : "border-border bg-surface hover:border-control",
                    )}
                  >
                    <input
                      type="radio"
                      name="search-mode"
                      value={option.value}
                      data-testid={option.testId}
                      checked={selected}
                      onChange={() => commitState({ ...state, mode: option.value })}
                      className="mt-1 h-4 w-4 shrink-0 accent-[var(--accent)]"
                    />
                    <span className="min-w-0">
                      <span className="block font-medium leading-5 text-text">
                        {option.label}
                      </span>
                      <span className="mt-0.5 block text-[0.8125rem] leading-5 text-muted">
                        {option.hint}
                      </span>
                    </span>
                  </label>
                );
              })}
            </div>

            <Checkbox
              data-testid="search-rerank"
              label="Rerank top results"
              description={
                IS_DEMO
                  ? "Reranking runs in the live stack."
                  : "Cross-encoder rerank of the top matches; slower on first use."
              }
              checked={IS_DEMO ? false : state.rerank}
              disabled={IS_DEMO}
              onChange={(event) => commitState({ ...state, rerank: event.target.checked })}
            />
          </div>

          <div className="space-y-2.5 border-t border-border pt-4">
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                data-testid="search-filters-toggle"
                aria-expanded={filtersOpen}
                aria-controls={FILTERS_PANEL_ID}
                onClick={() => setFiltersOpen((open) => !open)}
                leftIcon={<SlidersHorizontal />}
                rightIcon={filtersOpen ? <ChevronUp /> : <ChevronDown />}
              >
                {activeCount > 0 ? `Filters (${activeCount})` : "Filters"}
              </Button>
              {activeCount > 0 ? (
                <Button
                  variant="ghost"
                  data-testid="search-clear-filters"
                  onClick={clearFilters}
                >
                  Clear filters
                </Button>
              ) : null}
            </div>

            {chips.length > 0 ? (
              <ul className="flex flex-wrap items-center gap-1.5" aria-label="Active filters">
                {chips.map((chip) => (
                  <li key={chip.key}>
                    <span className="inline-flex items-center gap-1 rounded-full border border-border bg-raised pl-2.5 pr-1 text-xs leading-5 text-text">
                      <span>
                        <span className="text-muted">{chip.label}:</span> {chip.value}
                      </span>
                      <button
                        type="button"
                        aria-label={`Remove ${chip.label} filter`}
                        onClick={() => removeFilter(chip.key)}
                        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-muted transition-colors hover:bg-surface hover:text-text"
                      >
                        <X aria-hidden="true" className="h-3 w-3" />
                      </button>
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}

            {filtersOpen ? (
              <div
                id={FILTERS_PANEL_ID}
                className="rounded-lg border border-border bg-raised/50 p-4"
              >
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  <Field id="search-filter-doc-type-field" label="Document type">
                    <Select
                      data-testid="search-filter-doc-type"
                      value={state.filters.doc_type}
                      onChange={(event) => updateFilters({ doc_type: event.target.value })}
                    >
                      <option value="">Any type</option>
                      {DOC_TYPE_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </Field>

                  <Field id="search-filter-status-field" label="Status">
                    <Select
                      data-testid="search-filter-status"
                      value={state.filters.status}
                      onChange={(event) => updateFilters({ status: event.target.value })}
                    >
                      <option value="">Any status</option>
                      {STATUS_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </Field>

                  <Field id="search-filter-needs-review-field" label="Needs review">
                    <Select
                      data-testid="search-filter-needs-review"
                      value={state.filters.needs_review}
                      onChange={(event) =>
                        updateFilters({
                          needs_review: event.target.value as SearchFilterState["needs_review"],
                        })
                      }
                    >
                      <option value="">Any</option>
                      <option value="yes">Yes</option>
                      <option value="no">No</option>
                    </Select>
                  </Field>

                  <Field id="search-filter-has-findings-field" label="Findings">
                    <Select
                      data-testid="search-filter-has-findings"
                      value={state.filters.has_findings}
                      onChange={(event) =>
                        updateFilters({
                          has_findings: event.target.value as SearchFilterState["has_findings"],
                        })
                      }
                    >
                      <option value="">Any</option>
                      <option value="yes">With open findings</option>
                      <option value="no">Without open findings</option>
                    </Select>
                  </Field>

                  <Field id="search-filter-validation-rule-field" label="Validation rule">
                    <Select
                      data-testid="search-filter-validation-rule"
                      value={state.filters.validation_rule}
                      onChange={(event) => updateFilters({ validation_rule: event.target.value })}
                    >
                      <option value="">Any rule</option>
                      {RULE_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </Select>
                  </Field>

                  <Field id="search-filter-supplier-field" label="Supplier">
                    <Input
                      data-testid="search-filter-supplier"
                      value={state.filters.supplier}
                      placeholder="e.g. Acme"
                      onChange={(event) => updateFilters({ supplier: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-currency-field" label="Currency">
                    <Input
                      data-testid="search-filter-currency"
                      value={state.filters.currency}
                      placeholder="e.g. USD"
                      onChange={(event) => updateFilters({ currency: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-invoice-date-from-field" label="Invoice date from">
                    <Input
                      data-testid="search-filter-invoice-date-from"
                      type="date"
                      value={state.filters.invoice_date_from}
                      onChange={(event) =>
                        updateFilters({ invoice_date_from: event.target.value })
                      }
                    />
                  </Field>

                  <Field id="search-filter-invoice-date-to-field" label="Invoice date to">
                    <Input
                      data-testid="search-filter-invoice-date-to"
                      type="date"
                      value={state.filters.invoice_date_to}
                      onChange={(event) => updateFilters({ invoice_date_to: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-created-from-field" label="Created from">
                    <Input
                      data-testid="search-filter-created-from"
                      type="date"
                      value={state.filters.created_from}
                      onChange={(event) => updateFilters({ created_from: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-created-to-field" label="Created to">
                    <Input
                      data-testid="search-filter-created-to"
                      type="date"
                      value={state.filters.created_to}
                      onChange={(event) => updateFilters({ created_to: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-total-min-field" label="Minimum total">
                    <Input
                      data-testid="search-filter-total-min"
                      type="number"
                      inputMode="decimal"
                      step="0.01"
                      value={state.filters.total_min}
                      onChange={(event) => updateFilters({ total_min: event.target.value })}
                    />
                  </Field>

                  <Field id="search-filter-total-max-field" label="Maximum total">
                    <Input
                      data-testid="search-filter-total-max"
                      type="number"
                      inputMode="decimal"
                      step="0.01"
                      value={state.filters.total_max}
                      onChange={(event) => updateFilters({ total_max: event.target.value })}
                    />
                  </Field>

                  <Field
                    id="search-filter-batch-field"
                    label="Batch ID"
                    hint="UUID"
                    error={batchError}
                  >
                    <Input
                      data-testid="search-filter-batch"
                      value={state.filters.batch_id}
                      onChange={(event) => updateFilters({ batch_id: event.target.value })}
                    />
                  </Field>
                </div>
              </div>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {!hasQuery ? (
        <Card data-testid="search-empty-initial">
          <EmptyState
            icon={<Search />}
            title="Search across every extracted document"
            description="Find documents by exact terms, meaning, or both — try an example to get started."
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                {EXAMPLE_QUERIES.map((example) => (
                  <Button
                    key={example}
                    variant="secondary"
                    size="sm"
                    data-testid="search-example-query"
                    onClick={() => runExample(example)}
                  >
                    {example}
                  </Button>
                ))}
              </div>
            }
          />
          <CardContent className="border-t border-border">
            <h2 className="text-xs font-semibold uppercase tracking-[0.12em] text-muted">
              Search modes
            </h2>
            <ul className="mt-2 grid gap-2 text-sm leading-6 text-muted sm:grid-cols-3">
              <li>
                <span className="font-medium text-text">Keyword</span> — exact terms and BM25
                ranking.
              </li>
              <li>
                <span className="font-medium text-text">Semantic</span> — finds related meaning,
                even with different wording.
              </li>
              <li>
                <span className="font-medium text-text">Hybrid</span> — combines both signals and
                is recommended for most searches.
              </li>
            </ul>
          </CardContent>
        </Card>
      ) : hasBatchProblem ? (
        <Card>
          <CardContent className="flex flex-wrap items-start justify-between gap-3">
            <div role="alert" className="flex items-start gap-2 text-sm leading-6 text-text">
              <Info aria-hidden="true" className="mt-1 h-4 w-4 shrink-0 text-warning" />
              <p>
                The Batch ID filter isn&apos;t a UUID, so no search was sent. Fix the Batch ID
                field to search again.
              </p>
            </div>
            <Button variant="secondary" size="sm" onClick={() => setFiltersOpen(true)}>
              Show filters
            </Button>
          </CardContent>
        </Card>
      ) : isInitialLoading ? (
        <div role="status" aria-live="polite" className="space-y-3">
          <span className="sr-only">Searching documents…</span>
          {[0, 1, 2].map((index) => (
            <Card key={index}>
              <CardContent className="space-y-3">
                <Skeleton className="h-5 w-1/3" />
                <Skeleton className="h-3.5 w-2/3" />
                <Skeleton className="h-16 w-full" />
                <Skeleton className="h-3.5 w-1/2" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : isError ? (
        <Card data-testid="search-error">
          <ErrorState
            title="Couldn't search documents"
            message={errorMessage(searchQuery.error)}
            onRetry={() => {
              void searchQuery.refetch();
            }}
          />
        </Card>
      ) : isEmpty ? (
        <Card data-testid="search-empty">
          <EmptyState
            icon={<SearchX />}
            title="No documents match your search"
            description="Try fewer or different terms, or clear filters."
            action={
              <div className="flex flex-wrap items-center justify-center gap-2">
                {activeCount > 0 ? (
                  <Button variant="secondary" onClick={clearFilters}>
                    Clear filters
                  </Button>
                ) : null}
                {state.mode !== "keyword" ? (
                  <Button
                    variant="secondary"
                    onClick={() => commitState({ ...state, mode: "keyword" })}
                  >
                    Switch to keyword
                  </Button>
                ) : null}
              </div>
            }
          />
        </Card>
      ) : firstPage ? (
        <div className="space-y-3">
          <div
            data-testid="search-results-header"
            className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1"
          >
            <div className="flex flex-wrap items-center gap-2">
              <p
                data-testid="search-took"
                role="status"
                aria-live="polite"
                className="tabular text-sm font-medium text-text"
              >
                {resultCountLabel(firstPage.total)} · {fmtDurationMs(firstPage.took_ms)}
              </p>
              <span className="text-sm text-muted">
                · {searchModeLabel(firstPage.mode)}
              </span>
              {firstPage.reranked ? <Badge tone="accent">Reranked</Badge> : null}
            </div>
            {firstPage.lexical_backend ? (
              <span className="text-xs text-muted">
                Lexical backend: {firstPage.lexical_backend}
              </span>
            ) : null}
          </div>

          {firstPage.degraded ? (
            <div
              data-testid="search-degraded"
              role="status"
              className="flex items-start gap-2 rounded-xl border border-info/30 bg-info-soft px-4 py-3 text-sm leading-5 text-info-strong"
            >
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
              <p>Some ranking signals are unavailable — results use the remaining signals.</p>
            </div>
          ) : null}

          <div data-testid="search-results" className="space-y-3">
            {items.map((item, index) => (
              <SearchResultCard
                key={`${item.document_id}-${item.chunk_id}-${index}`}
                item={item}
                query={committedQuery}
              />
            ))}
          </div>

          {searchQuery.hasNextPage ? (
            <div className="flex justify-center pt-1">
              <Button
                variant="secondary"
                data-testid="search-load-more"
                loading={searchQuery.isFetchingNextPage}
                loadingLabel="Loading more…"
                onClick={() => {
                  void searchQuery.fetchNextPage();
                }}
              >
                Load more results
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function SearchResultCard({ item, query }: { item: SearchItem; query: string }) {
  const doc = item.document;
  const supplier = doc.supplier_name?.trim() ?? "";
  const invoice = doc.invoice_number?.trim() ?? "";
  const filename = doc.filename?.trim() ?? "";
  const title = supplier || invoice || filename || `Document ${item.document_id.slice(0, 8)}`;
  const secondaryParts: string[] = [];
  if (supplier && invoice) secondaryParts.push(invoice);
  if (filename && filename !== title) secondaryParts.push(filename);
  const secondary = secondaryParts.join(" · ");
  const href = `/documents/${item.document_id}?page=${item.page_no}&tab=extraction`;
  const segments = splitHighlight(item.snippet, queryTerms(query));
  const breakdown = breakdownEntries(item.score_breakdown);

  return (
    <Card data-testid="search-result" data-document-id={item.document_id}>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 className="text-base font-semibold leading-6 tracking-[-0.01em]">
              <Link to={href} className="text-text hover:text-accent">
                {title}
              </Link>
            </h2>
            {secondary ? (
              <p className="mt-0.5 text-[0.8125rem] leading-5 text-muted">{secondary}</p>
            ) : null}
          </div>
          <StatusBadge
            status={doc.status}
            reviewStatus={doc.review_status}
            needsReview={doc.needs_review}
            isNearDuplicate={doc.is_near_duplicate}
          />
        </div>

        <p className="tabular text-[0.8125rem] leading-5 text-muted">
          Invoice date {fmtDate(doc.invoice_date)} · Total {fmtMoney(doc.total, doc.currency)} ·{" "}
          {docTypeLabel(doc.doc_type)}
        </p>

        <p className="text-sm leading-6 text-text">
          {segments.map((segment, index) =>
            segment.match ? (
              <mark
                key={index}
                className="rounded-sm bg-accent-soft px-0.5 text-accent-strong"
              >
                {segment.text}
              </mark>
            ) : (
              <span key={index}>{segment.text}</span>
            ),
          )}
        </p>

        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <Link
            to={href}
            data-testid="search-result-page"
            className="inline-flex min-h-6 items-center text-[0.8125rem] font-medium"
          >
            Matched on page {item.page_no}
          </Link>
          {breakdown.length > 0 ? (
            <ul className="flex flex-wrap items-center gap-1.5" aria-label="Score breakdown">
              {breakdown.map((entry) => (
                <li key={entry.key}>
                  <span
                    title={entry.title}
                    className="tabular inline-flex items-center gap-1 rounded-full border border-border bg-raised px-2 py-0.5 text-[0.6875rem] leading-5 text-muted"
                  >
                    <span className="font-medium text-text">{entry.label}</span>
                    {entry.display}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </CardContent>
    </Card>
  );
}
