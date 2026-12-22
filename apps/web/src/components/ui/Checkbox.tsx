import {
  forwardRef,
  useCallback,
  useEffect,
  useId,
  useRef,
  type InputHTMLAttributes,
  type ReactNode,
} from "react";
import { Check, Minus } from "lucide-react";
import { cn } from "./cn";

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type"> {
  /** Visible label; the whole label row is a >= 24px click target. */
  label?: ReactNode;
  /** Optional second line (plain text, muted). */
  description?: ReactNode;
  /** Shows the mixed state (e.g. "some rows selected"). */
  indeterminate?: boolean;
  wrapperClassName?: string;
}

/**
 * Styled native checkbox with a visible label. Visual states live in
 * styles.css (.ll-checkbox) so `:indeterminate` works without JS styling.
 */
export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, description, indeterminate = false, className, wrapperClassName, id, disabled, ...rest },
  ref,
) {
  const autoId = useId();
  const inputId = id ?? `checkbox-${autoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const innerRef = useRef<HTMLInputElement | null>(null);

  const setRef = useCallback(
    (node: HTMLInputElement | null) => {
      innerRef.current = node;
      if (typeof ref === "function") ref(node);
      else if (ref) ref.current = node;
    },
    [ref],
  );

  useEffect(() => {
    if (innerRef.current) innerRef.current.indeterminate = indeterminate;
  }, [indeterminate]);

  const box = (
    <span className="relative inline-grid shrink-0 place-content-center">
      <input
        ref={setRef}
        id={inputId}
        type="checkbox"
        disabled={disabled}
        className={cn("ll-checkbox", className)}
        {...rest}
      />
      <Check aria-hidden="true" strokeWidth={3} className="ll-checkbox-icon ll-checkbox-icon--check h-3 w-3" />
      <Minus aria-hidden="true" strokeWidth={3} className="ll-checkbox-icon ll-checkbox-icon--minus h-3 w-3" />
    </span>
  );

  if (label === undefined && description === undefined) return box;

  return (
    <label
      htmlFor={inputId}
      className={cn(
        "group inline-flex min-h-6 items-start gap-2.5 py-0.5 text-sm leading-6 text-text",
        disabled && "cursor-not-allowed opacity-60",
        wrapperClassName,
      )}
    >
      {box}
      <span className="min-w-0">
        {label}
        {description ? <span className="block text-[0.8125rem] leading-5 text-muted">{description}</span> : null}
      </span>
    </label>
  );
});
