import { Fragment, useMemo, useState, type ChangeEvent, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, FileText, Plus, Trash2 } from "lucide-react";
import {
  Button,
  ConfidenceChip,
  EmptyState,
  Field,
  FormErrorSummary,
  Input,
  Select,
  Textarea,
  cn,
  useToast,
  type ErrorSummaryItem,
} from "../../components/ui";
import { useApi } from "../../data/DataContext";
import { errorMessage } from "../../lib/api-error";
import { docTypeLabel, fieldLabel } from "../../lib/domain";
import { fmtDateLong, fmtNumber, fmtPercent } from "../../lib/format";
import type { EvidenceEntry, Extraction, ExtractionPatch, LineItem } from "../../types";
import {
  DOCUMENT_TYPE_OPTIONS,
  FORM_FIELD_ORDER,
  SCALAR_MAX_LENGTH,
  TEXTAREA_FIELDS,
  buildExtractionPatch,
  createDraftLineItem,
  draftLineItemNumbers,
  draftsEqual,
  evidenceForField,
  extractionForRecord,
  fieldElementId,
  firstEvidencePage,
  isValidIsoDate,
  lineItemMathMismatch,
  parseDraft,
  validateDraft,
  type DraftLineItem,
  type DraftState,
  type FieldErrors,
  type LineItemEditableField,
  type ScalarField,
} from "./helpers";

const REASON_MAX_LENGTH = 500;

const LINE_META_FIELDS: ReadonlyArray<{ sub: LineItemEditableField; label: string }> = [
  { sub: "description", label: "Description" },
  { sub: "quantity", label: "Qty" },
  { sub: "unit_price", label: "Unit price" },
  { sub: "amount", label: "Line total" },
];

const SOURCE_BUTTON_CLASS =
  "inline-flex min-h-6 items-center gap-1 rounded-md border border-border bg-surface px-2 py-0.5 text-xs font-medium text-accent transition-colors hover:bg-raised hover:underline focus-visible:underline";

function fieldHint(field: ScalarField, value: string): string | undefined {
  if (field === "invoice_date" || field === "due_date") {
    return isValidIsoDate(value)
      ? `Date shown as ${fmtDateLong(value)}; enter YYYY-MM-DD`
      : "Date shown as 27 March 2026; enter YYYY-MM-DD";
  }
  if (field === "currency") return "ISO currency code, e.g. USD";
  return undefined;
}

// ---------------------------------------------------------------------------
// Panel wrapper: handles a missing extraction without calling hooks conditionally
// ---------------------------------------------------------------------------

export interface ExtractionPanelProps {
  documentId: string;
  recordIndex: number;
  extraction: Extraction | null;
  threshold: number;
  activeField: string | null;
  onActivateField: (field: string, options?: { switchPage?: boolean }) => void;
}

export function ExtractionPanel({ extraction, ...rest }: ExtractionPanelProps) {
  if (!extraction) {
    return (
      <div data-testid="extraction-panel">
        <EmptyState
          title="No extraction data"
          description="No fields were extracted for this record. Reprocess the document to try again, or check the Raw text tab."
        />
      </div>
    );
  }
  return <ExtractionForm {...rest} extraction={extraction} />;
}

// ---------------------------------------------------------------------------
// Extraction form
// ---------------------------------------------------------------------------

interface ExtractionFormProps {
  documentId: string;
  recordIndex: number;
  extraction: Extraction;
  threshold: number;
  activeField: string | null;
  onActivateField: (field: string, options?: { switchPage?: boolean }) => void;
}

function ExtractionForm({
  documentId,
  recordIndex,
  extraction,
  threshold,
  activeField,
  onActivateField,
}: ExtractionFormProps) {
  const api = useApi();
  const qc = useQueryClient();
  const { toast } = useToast();

  const original = extraction.data;
  const originalLineItems = useMemo<LineItem[]>(
    () => (Array.isArray(original.line_items) ? original.line_items : []),
    [original],
  );
  const initialDraft = useMemo(() => parseDraft(original), [original]);

  const [draft, setDraft] = useState<DraftState>(() => parseDraft(original));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [reason, setReason] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const patch = useMemo(
    () => buildExtractionPatch(original, draft, originalLineItems),
    [original, draft, originalLineItems],
  );
  const dirty = patch.changed || !draftsEqual(draft, initialDraft);

  const summaryItems: ErrorSummaryItem[] = [
    ...(formError ? [{ message: formError }] : []),
    ...Object.entries(errors).map(([key, message]) => ({
      fieldId: fieldElementId(key),
      message,
    })),
  ];

  // --- draft mutation helpers (keep existing errors in sync, never add new ones while typing)
  function applyDraft(next: DraftState) {
    setDraft(next);
    setFormError((previous) => (previous ? null : previous));
    setErrors((previous) => {
      const keys = Object.keys(previous);
      if (keys.length === 0) return previous;
      const fresh = validateDraft(next);
      const updated: FieldErrors = {};
      for (const key of keys) {
        if (fresh[key]) updated[key] = fresh[key];
      }
      return updated;
    });
  }

  function setFieldValue(field: ScalarField, value: string) {
    applyDraft({ ...draft, fields: { ...draft.fields, [field]: value } });
  }

  function updateLineItem(index: number, sub: LineItemEditableField, value: string) {
    const lineItems = draft.lineItems.map((row, rowIndex) =>
      rowIndex === index ? { ...row, [sub]: value } : row,
    );
    applyDraft({ ...draft, lineItems });
  }

  function addLineItem() {
    applyDraft({ ...draft, lineItems: [...draft.lineItems, createDraftLineItem()] });
  }

  function removeLineItem(index: number) {
    const lineItems = draft.lineItems.filter((_, rowIndex) => rowIndex !== index);
    setDraft({ ...draft, lineItems });
    setFormError((previous) => (previous ? null : previous));
    // Indices shift: drop line-item errors rather than point them at the wrong row.
    setErrors((previous) => {
      const updated: FieldErrors = {};
      for (const [key, message] of Object.entries(previous)) {
        if (!key.startsWith("line_items.")) updated[key] = message;
      }
      return updated;
    });
  }

  function handleBlur(key: string) {
    const fresh = validateDraft(draft);
    setErrors((previous) => {
      const updated: FieldErrors = { ...previous };
      if (fresh[key]) updated[key] = fresh[key];
      else delete updated[key];
      return updated;
    });
  }

  function handleDiscard() {
    setDraft(parseDraft(original));
    setErrors({});
    setFormError(null);
    setReason("");
    setAttempt(0);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;

    const nextErrors = validateDraft(draft);
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors);
      setFormError(null);
      setAttempt((value) => value + 1);
      return;
    }

    const nextPatch = buildExtractionPatch(original, draft, originalLineItems);
    if (!nextPatch.changed) {
      toast({ title: "No changes to save.", tone: "info" });
      return;
    }

    const trimmedReason = reason.trim();
    const body: ExtractionPatch = {
      record_index: recordIndex,
      ...(nextPatch.fields ? { fields: nextPatch.fields } : {}),
      ...(nextPatch.line_items ? { line_items: nextPatch.line_items } : {}),
      ...(trimmedReason ? { reason: trimmedReason.slice(0, REASON_MAX_LENGTH) } : {}),
    };

    setSaving(true);
    setFormError(null);
    try {
      const updated = await api.patchExtraction(documentId, body);
      qc.setQueryData(["document", documentId], updated);
      const savedExtraction = extractionForRecord(updated, recordIndex) ?? extraction;
      setDraft(parseDraft(savedExtraction.data));
      setErrors({});
      setFormError(null);
      setReason("");
      toast({
        title: "Correction saved",
        description: "Validation re-ran on the updated fields.",
        tone: "success",
      });
      void qc.invalidateQueries({ queryKey: ["document", documentId] });
      void qc.invalidateQueries({ queryKey: ["document-history", documentId] });
      void qc.invalidateQueries({ queryKey: ["documents"] });
      void qc.invalidateQueries({ queryKey: ["stats", "overview"] });
    } catch (error) {
      const message = errorMessage(error);
      setFormError(message);
      setAttempt((value) => value + 1);
      toast({
        title: "Couldn't save correction",
        description: message,
        tone: "error",
      });
    } finally {
      setSaving(false);
    }
  }

  // --- scalar field controls ------------------------------------------------
  function renderFieldControl(field: ScalarField) {
    const value = draft.fields[field] ?? "";
    const common = {
      disabled: saving,
      onFocus: () => onActivateField(field, { switchPage: true }),
      onBlur: () => handleBlur(field),
    };

    if (field === "document_type") {
      const selectValue = (DOCUMENT_TYPE_OPTIONS as readonly string[]).includes(value) ? value : "";
      return (
        <Select
          {...common}
          value={selectValue}
          onChange={(event) => setFieldValue(field, event.target.value)}
        >
          <option value="">Not set</option>
          {DOCUMENT_TYPE_OPTIONS.map((type) => (
            <option key={type} value={type}>
              {docTypeLabel(type)}
            </option>
          ))}
        </Select>
      );
    }

    if (field === "invoice_date" || field === "due_date") {
      return (
        <Input
          {...common}
          value={value}
          placeholder="YYYY-MM-DD"
          inputMode="numeric"
          autoComplete="off"
          onChange={(event) => setFieldValue(field, event.target.value)}
        />
      );
    }

    if (field === "currency") {
      return (
        <Input
          {...common}
          value={value}
          maxLength={3}
          placeholder="USD"
          autoComplete="off"
          className="uppercase"
          onChange={(event) => setFieldValue(field, event.target.value.toUpperCase())}
        />
      );
    }

    if (field === "subtotal" || field === "tax" || field === "total") {
      return (
        <Input
          {...common}
          value={value}
          inputMode="decimal"
          placeholder="0.00"
          autoComplete="off"
          className="text-right tabular"
          onChange={(event) => setFieldValue(field, event.target.value)}
        />
      );
    }

    if (TEXTAREA_FIELDS.includes(field)) {
      return (
        <Textarea
          {...common}
          value={value}
          rows={2}
          maxLength={SCALAR_MAX_LENGTH[field]}
          onChange={(event) => setFieldValue(field, event.target.value)}
        />
      );
    }

    return (
      <Input
        {...common}
        value={value}
        maxLength={SCALAR_MAX_LENGTH[field]}
        autoComplete="off"
        onChange={(event) => setFieldValue(field, event.target.value)}
      />
    );
  }

  return (
    <div data-testid="extraction-panel">
      <p className="mb-3 text-xs leading-5 text-muted">
        Confidence estimates how likely the extracted value is correct; it does not prove it. Values
        below your {fmtPercent(threshold)} review threshold are marked Check this. Select a field to
        highlight its source region.
      </p>

      <form noValidate onSubmit={handleSubmit} data-testid="extraction-form">
        {summaryItems.length > 0 ? (
          <FormErrorSummary
            errors={summaryItems}
            focusKey={attempt}
            title={formError ? "Couldn't save your correction" : "There is a problem"}
            className="mb-4"
          />
        ) : null}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {FORM_FIELD_ORDER.map((field) => {
            const confidence = extraction.confidence[field];
            const entries = evidenceForField(extraction.evidence, field);
            const sourcePage = firstEvidencePage(entries);
            const manualOnly = entries.length > 0 && sourcePage === null;
            const isActive = activeField === field;
            const label = fieldLabel(field);
            return (
              <div
                key={field}
                data-testid={`field-${field}`}
                data-field={field}
                onMouseEnter={() => onActivateField(field, { switchPage: false })}
                className={cn(
                  "rounded-lg p-2.5 transition-colors duration-150",
                  TEXTAREA_FIELDS.includes(field) && "sm:col-span-2",
                  isActive ? "bg-accent-soft/50 ring-1 ring-accent/40" : "bg-transparent",
                )}
              >
                <Field
                  id={fieldElementId(field)}
                  label={label}
                  hint={fieldHint(field, draft.fields[field] ?? "")}
                  error={errors[field]}
                >
                  {renderFieldControl(field)}
                </Field>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  <ConfidenceChip score={confidence} threshold={threshold} />
                  {sourcePage !== null ? (
                    <button
                      type="button"
                      data-testid={`source-${field}`}
                      aria-label={`Show source for ${label} on page ${sourcePage}`}
                      onClick={() => onActivateField(field, { switchPage: true })}
                      className={SOURCE_BUTTON_CLASS}
                    >
                      <FileText aria-hidden="true" className="h-3.5 w-3.5" />
                      Source: page {sourcePage}
                    </button>
                  ) : manualOnly ? (
                    <span className="text-xs text-muted">Manual edit — no source region</span>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>

        {/* Line items ------------------------------------------------------ */}
        <section data-testid="line-items-editor" className="mt-5 border-t border-border pt-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold leading-6 text-text">Line items</h3>
              <p className="text-xs leading-5 text-muted">
                {draft.lineItems.length > 0
                  ? `${draft.lineItems.length} ${draft.lineItems.length === 1 ? "line" : "lines"}`
                  : "No line items extracted. Add one if the document has line items."}
              </p>
            </div>
            <Button
              size="sm"
              variant="secondary"
              data-testid="add-line-item"
              onClick={addLineItem}
              disabled={saving}
              leftIcon={<Plus />}
            >
              Add line item
            </Button>
          </div>

          {draft.lineItems.length > 0 ? (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[34rem] border-separate border-spacing-0 text-sm">
                <thead>
                  <tr className="text-left text-xs font-medium text-muted">
                    <th scope="col" className="w-7 pb-1 pr-1 font-medium">
                      #
                    </th>
                    <th scope="col" className="pb-1 pr-2 font-medium">
                      Description
                    </th>
                    <th scope="col" className="w-20 pb-1 pr-2 font-medium">
                      Qty
                    </th>
                    <th scope="col" className="w-24 pb-1 pr-2 font-medium">
                      Unit price
                    </th>
                    <th scope="col" className="w-24 pb-1 pr-2 font-medium">
                      Line total
                    </th>
                    <th scope="col" className="w-9 pb-1 font-medium">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {draft.lineItems.map((row, index) => (
                    <LineItemRows
                      key={row.key}
                      row={row}
                      index={index}
                      saving={saving}
                      errors={errors}
                      lineConfidence={
                        extraction.line_item_confidence && Array.isArray(extraction.line_item_confidence)
                          ? extraction.line_item_confidence[index] ?? null
                          : null
                      }
                      evidence={extraction.evidence}
                      threshold={threshold}
                      onChange={updateLineItem}
                      onBlur={handleBlur}
                      onRemove={removeLineItem}
                      onActivateField={onActivateField}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>

        {/* Reason ---------------------------------------------------------- */}
        <div className="mt-5">
          <Field
            id="detail-save-reason"
            label="Reason for change (optional)"
            hint="Recorded in the audit history."
          >
            <Input
              data-testid="save-reason"
              value={reason}
              maxLength={REASON_MAX_LENGTH}
              disabled={saving}
              autoComplete="off"
              placeholder="e.g. Corrected total from page 2"
              onChange={(event) => setReason(event.target.value)}
            />
          </Field>
        </div>

        {/* Save bar -------------------------------------------------------- */}
        <div className="sticky bottom-0 z-10 -mx-4 mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface px-4 py-3 sm:-mx-5 sm:px-5">
          <span aria-live="polite" className="text-xs text-muted">
            {dirty ? "Unsaved changes" : "No unsaved changes"}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            {dirty ? (
              <Button
                variant="secondary"
                data-testid="discard-changes"
                onClick={handleDiscard}
                disabled={saving}
              >
                Discard changes
              </Button>
            ) : null}
            <Button
              type="submit"
              data-testid="save-correction"
              loading={saving}
              loadingLabel="Saving correction…"
            >
              Save correction
            </Button>
          </div>
        </div>
      </form>
    </div>
  );
}

// ---------------------------------------------------------------------------
// One line item = main row + meta row (confidence, evidence, math hint, errors)
// ---------------------------------------------------------------------------

interface LineItemRowsProps {
  row: DraftLineItem;
  index: number;
  saving: boolean;
  errors: FieldErrors;
  lineConfidence: Record<string, number> | null;
  evidence: Record<string, EvidenceEntry[]>;
  threshold: number;
  onChange: (index: number, sub: LineItemEditableField, value: string) => void;
  onBlur: (key: string) => void;
  onRemove: (index: number) => void;
  onActivateField: (field: string, options?: { switchPage?: boolean }) => void;
}

function LineItemRows({
  row,
  index,
  saving,
  errors,
  lineConfidence,
  evidence,
  threshold,
  onChange,
  onBlur,
  onRemove,
  onActivateField,
}: LineItemRowsProps) {
  const lineNo = index + 1;
  const math = lineItemMathMismatch(draftLineItemNumbers(row));

  const fieldProps = (sub: LineItemEditableField, ariaLabel: string, className?: string) => {
    const key = `line_items.${index}.${sub}`;
    const id = fieldElementId(key);
    const message = errors[key];
    return {
      "aria-label": ariaLabel,
      id,
      invalid: Boolean(message),
      "aria-describedby": message ? `${id}-error` : undefined,
      value: row[sub],
      disabled: saving,
      autoComplete: "off" as const,
      className: cn("h-8 text-[0.8125rem]", className),
      onChange: (event: ChangeEvent<HTMLInputElement>) => onChange(index, sub, event.target.value),
      onBlur: () => onBlur(key),
      onFocus: () => onActivateField(key, { switchPage: true }),
    };
  };

  return (
    <Fragment>
      <tr data-testid={`line-item-row-${index}`} data-line-item-index={index}>
        <td className="pt-2 align-top text-xs tabular text-muted">{lineNo}</td>
        <td className="pb-1 pr-2 pt-2 align-top">
          <Input {...fieldProps("description", `Description line ${lineNo}`)} />
        </td>
        <td className="pb-1 pr-2 pt-2 align-top">
          <Input
            {...fieldProps("quantity", `Qty line ${lineNo}`, "text-right tabular")}
            inputMode="decimal"
          />
        </td>
        <td className="pb-1 pr-2 pt-2 align-top">
          <Input
            {...fieldProps("unit_price", `Unit price line ${lineNo}`, "text-right tabular")}
            inputMode="decimal"
          />
        </td>
        <td className="pb-1 pr-2 pt-2 align-top">
          <Input
            {...fieldProps("amount", `Line total line ${lineNo}`, "text-right tabular")}
            inputMode="decimal"
          />
        </td>
        <td className="pb-1 pt-2 text-right align-top">
          <Button
            size="sm"
            variant="ghost"
            aria-label={`Remove line item ${lineNo}`}
            data-testid={`remove-line-item-${index}`}
            onClick={() => onRemove(index)}
            disabled={saving}
            className="h-8 w-8 px-0 text-muted hover:text-danger"
          >
            <Trash2 aria-hidden="true" />
          </Button>
        </td>
      </tr>
      <tr>
        <td />
        <td colSpan={5} className="pb-3">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
            {LINE_META_FIELDS.map(({ sub, label }) => {
              const key = `line_items.${index}.${sub}`;
              const score = lineConfidence ? lineConfidence[sub] : undefined;
              const sourcePage = firstEvidencePage(evidenceForField(evidence, key));
              return (
                <Fragment key={sub}>
                  {typeof score === "number" ? (
                    <span className="inline-flex items-center gap-1">
                      <span className="text-[0.6875rem] text-muted">{label}</span>
                      <ConfidenceChip score={score} threshold={threshold} showWord={false} />
                    </span>
                  ) : null}
                  {sourcePage !== null ? (
                    <button
                      type="button"
                      data-testid={`source-${key}`}
                      aria-label={`Show source for line ${lineNo} ${label} on page ${sourcePage}`}
                      onClick={() => onActivateField(key, { switchPage: true })}
                      className={SOURCE_BUTTON_CLASS}
                    >
                      <FileText aria-hidden="true" className="h-3.5 w-3.5" />
                      Source: page {sourcePage}
                    </button>
                  ) : null}
                </Fragment>
              );
            })}
          </div>

          {math ? (
            <p className="mt-1.5 text-xs font-medium leading-5 text-warning-strong">
              Qty × Unit price = {fmtNumber(math.product, 2)}, not {fmtNumber(math.amount, 2)}.
            </p>
          ) : null}

          {LINE_META_FIELDS.map(({ sub }) => {
            const key = `line_items.${index}.${sub}`;
            const message = errors[key];
            if (!message) return null;
            return (
              <p
                key={sub}
                id={`${fieldElementId(key)}-error`}
                className="mt-1.5 flex items-start gap-1.5 text-xs font-medium leading-5 text-danger"
              >
                <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{message}</span>
              </p>
            );
          })}
        </td>
      </tr>
    </Fragment>
  );
}

export default ExtractionPanel;
