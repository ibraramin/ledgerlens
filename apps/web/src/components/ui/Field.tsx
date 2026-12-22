import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from "react";
import { AlertCircle } from "lucide-react";
import { cn } from "./cn";

/** Props Field injects into its control (Input, Select, Textarea, …). */
export interface FieldControlProps {
  id: string;
  "aria-describedby"?: string;
  "aria-invalid"?: true;
  "aria-required"?: true;
}

export interface FieldProps {
  /** Control id. Auto-generated when omitted; pass an explicit id when the error summary links here. */
  id?: string;
  /** Visible label — always rendered, never a placeholder. */
  label: ReactNode;
  /** Format hint shown before the control and linked with aria-describedby. */
  hint?: ReactNode;
  /** Error message: what's wrong + how to fix. Rendered with an icon and linked to the control. */
  error?: ReactNode;
  required?: boolean;
  className?: string;
  labelClassName?: string;
  /** A single form control (props are injected) or a render prop receiving the a11y props. */
  children: ReactNode | ((props: FieldControlProps) => ReactNode);
}

/**
 * Form field wrapper: label + optional hint + control + inline error.
 * Errors are described in text, tied via aria-describedby/aria-invalid and
 * marked with an icon — never colour alone (RESEARCH.md §5).
 */
export function Field({
  id,
  label,
  hint,
  error,
  required = false,
  className,
  labelClassName,
  children,
}: FieldProps) {
  const autoId = useId();
  const controlId = id ?? `field-${autoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const hasError = error !== undefined && error !== null && error !== false && error !== "";
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = hasError ? `${controlId}-error` : undefined;

  const controlProps: FieldControlProps = {
    id: controlId,
    "aria-describedby": [hintId, errorId].filter(Boolean).join(" ") || undefined,
    "aria-invalid": hasError ? true : undefined,
    "aria-required": required ? true : undefined,
  };

  let control: ReactNode;
  if (typeof children === "function") {
    control = children(controlProps);
  } else if (isValidElement<Record<string, unknown>>(children)) {
    const existing = children.props["aria-describedby"];
    const describedBy =
      [typeof existing === "string" ? existing : null, hintId, errorId].filter(Boolean).join(" ") || undefined;
    control = cloneElement(children as ReactElement<Record<string, unknown>>, {
      ...controlProps,
      "aria-describedby": describedBy,
    });
  } else {
    control = children;
  }

  return (
    <div className={className}>
      <label
        htmlFor={controlId}
        className={cn("block text-sm font-medium leading-5 text-text", labelClassName)}
      >
        {label}
        {required ? <span className="ml-1.5 text-[0.8125rem] font-normal text-muted">(required)</span> : null}
      </label>
      {hint ? (
        <p id={hintId} className="mt-1 text-[0.8125rem] leading-5 text-muted">
          {hint}
        </p>
      ) : null}
      <div className="mt-1.5">{control}</div>
      {hasError ? (
        <p
          id={errorId}
          className="mt-1.5 flex items-start gap-1.5 text-[0.8125rem] font-medium leading-5 text-danger"
        >
          <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{error}</span>
        </p>
      ) : null}
    </div>
  );
}
