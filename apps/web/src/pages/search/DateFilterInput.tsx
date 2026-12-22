import { useEffect, useId, useState, type InputHTMLAttributes } from "react";
import { AlertCircle } from "lucide-react";
import { Input } from "../../components/ui";

export const DATE_FILTER_HINT = "YYYY-MM-DD, e.g. 2026-01-31";
export const DATE_FILTER_ERROR = "Enter a valid date as YYYY-MM-DD, e.g. 2026-01-31.";

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** True only for a real calendar date in strict YYYY-MM-DD form. */
export function isValidIsoDate(value: string | null | undefined): boolean {
  if (!value) return false;
  const trimmed = value.trim();
  if (!ISO_DATE_RE.test(trimmed)) return false;
  const [year, month, day] = trimmed.split("-").map(Number);
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const date = new Date(`${trimmed}T00:00:00Z`);
  return (
    !Number.isNaN(date.getTime()) &&
    date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day
  );
}

export interface DateFilterInputProps
  extends Omit<
    InputHTMLAttributes<HTMLInputElement>,
    "type" | "value" | "onChange" | "placeholder" | "inputMode" | "maxLength" | "autoComplete"
  > {
  /** Committed ISO date (YYYY-MM-DD) or empty string. */
  value: string;
  /** Called only when the draft becomes empty or a valid ISO date. */
  onCommit: (value: string) => void;
}

/**
 * Locale-independent date filter control: plain text with a YYYY-MM-DD
 * placeholder and inline validation. Invalid drafts stay local (never sent
 * to the API) and keep their text; a valid or empty value commits upward.
 */
export function DateFilterInput({
  value,
  onCommit,
  id,
  "aria-describedby": describedBy,
  "aria-invalid": ariaInvalidProp,
  ...rest
}: DateFilterInputProps) {
  const autoId = useId();
  const inputId = id ?? `date-filter-${autoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [draft, setDraft] = useState(value);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  const trimmed = draft.trim();
  const invalid = trimmed.length > 0 && !isValidIsoDate(trimmed);
  const errorId = `${inputId}-date-error`;
  const ariaInvalid =
    invalid || ariaInvalidProp === true || ariaInvalidProp === "true" ? true : undefined;
  const ariaDescribedBy =
    [describedBy, invalid ? errorId : null].filter(Boolean).join(" ") || undefined;

  return (
    <div>
      <Input
        {...rest}
        id={inputId}
        type="text"
        inputMode="numeric"
        placeholder="YYYY-MM-DD"
        maxLength={10}
        autoComplete="off"
        value={draft}
        aria-invalid={ariaInvalid}
        aria-describedby={ariaDescribedBy}
        onChange={(event) => {
          const next = event.target.value;
          setDraft(next);
          const nextTrimmed = next.trim();
          if (nextTrimmed === "") {
            if (value !== "") onCommit("");
          } else if (isValidIsoDate(nextTrimmed) && nextTrimmed !== value) {
            onCommit(nextTrimmed);
          }
        }}
      />
      {invalid ? (
        <p
          id={errorId}
          className="mt-1.5 flex items-start gap-1.5 text-[0.8125rem] font-medium leading-5 text-danger"
        >
          <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{DATE_FILTER_ERROR}</span>
        </p>
      ) : null}
    </div>
  );
}
