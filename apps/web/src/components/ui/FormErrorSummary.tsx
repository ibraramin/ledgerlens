import { useEffect, useId, useRef, type MouseEvent } from "react";
import { AlertCircle } from "lucide-react";
import { cn } from "./cn";

export interface ErrorSummaryItem {
  /** Id of the invalid control; makes the message a link that moves focus there. */
  fieldId?: string;
  message: string;
}

export interface FormErrorSummaryProps {
  errors: ErrorSummaryItem[];
  /** Heading. Defaults to "There is a problem" (GOV.UK pattern). */
  title?: string;
  /** Change this value on every failed submit to re-focus the summary even when the messages repeat. */
  focusKey?: string | number;
  className?: string;
}

/**
 * GOV.UK-style error summary: placed at the top of a form, receives focus on
 * a failed submit, and links each message to its field. The inline Field
 * error must use the exact same wording (RESEARCH.md §5).
 */
export function FormErrorSummary({
  errors,
  title = "There is a problem",
  focusKey,
  className,
}: FormErrorSummaryProps) {
  const titleId = useId();
  const containerRef = useRef<HTMLDivElement>(null);
  const previousCount = useRef(0);
  const previousFocusKey = useRef<string | number | undefined>(undefined);

  // Focus the summary when it first appears, or on a new failed submit
  // (focusKey changes). Editing a field so an existing error clears must NOT
  // steal focus from the field the person is typing in.
  useEffect(() => {
    const count = errors.length;
    const justAppeared = count > 0 && previousCount.current === 0;
    const newAttempt =
      count > 0 && focusKey !== undefined && focusKey !== previousFocusKey.current;
    previousCount.current = count;
    previousFocusKey.current = focusKey;
    if (justAppeared || newAttempt) containerRef.current?.focus();
  }, [errors.length, focusKey]);

  if (errors.length === 0) return null;

  const focusField = (fieldId: string) => (event: MouseEvent<HTMLAnchorElement>) => {
    const field = document.getElementById(fieldId);
    if (!field) return; // let the browser follow the hash as a fallback
    event.preventDefault();
    field.focus({ preventScroll: true });
    field.scrollIntoView({ block: "center" });
  };

  return (
    <div
      ref={containerRef}
      tabIndex={-1}
      role="alert"
      aria-labelledby={titleId}
      className={cn(
        "focus-ring-always rounded-xl border border-danger/35 border-l-4 border-l-danger bg-danger-soft p-4 sm:p-5",
        className,
      )}
    >
      <h2 id={titleId} className="flex items-center gap-2 text-[0.9375rem] font-semibold leading-6 text-danger-strong">
        <AlertCircle aria-hidden="true" className="h-[18px] w-[18px] shrink-0" />
        <span>{title}</span>
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-danger-strong marker:text-danger">
        {errors.map((error, index) => (
          <li key={`${error.fieldId ?? "form"}-${index}`}>
            {error.fieldId ? (
              <a
                href={`#${error.fieldId}`}
                onClick={focusField(error.fieldId)}
                className="font-medium text-danger-strong underline decoration-danger/50 underline-offset-2 hover:text-danger-strong hover:decoration-2"
              >
                {error.message}
              </a>
            ) : (
              <span className="font-medium">{error.message}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
