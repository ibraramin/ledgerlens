import { forwardRef, type InputHTMLAttributes, type ReactNode } from "react";
import { cn } from "./cn";

export interface InputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "size"> {
  /** Applies the error border. Field also sets aria-invalid, which Input honours. */
  invalid?: boolean;
  /** Decorative leading icon (aria-hidden). */
  leadingIcon?: ReactNode;
  /** Interactive slot pinned inside the right edge, e.g. a "Show password" button. */
  trailingSlot?: ReactNode;
  wrapperClassName?: string;
}

const BASE =
  "h-9 w-full rounded-lg border bg-surface text-sm text-text shadow-xs transition-colors duration-150 placeholder:text-muted disabled:cursor-not-allowed disabled:bg-raised disabled:text-muted disabled:opacity-70";

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { invalid = false, leadingIcon, trailingSlot, className, wrapperClassName, type = "text", ...rest },
  ref,
) {
  const ariaInvalid = rest["aria-invalid"];
  const isInvalid = invalid || ariaInvalid === true || ariaInvalid === "true";

  const input = (
    <input
      ref={ref}
      type={type}
      {...rest}
      aria-invalid={isInvalid ? true : undefined}
      className={cn(
        BASE,
        isInvalid ? "border-danger hover:border-danger" : "border-control hover:border-text/70",
        leadingIcon ? "pl-9" : "pl-3",
        trailingSlot ? "pr-10" : "pr-3",
        className,
      )}
    />
  );

  if (!leadingIcon && !trailingSlot) return input;

  return (
    <div className={cn("relative", wrapperClassName)}>
      {leadingIcon ? (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 left-0 flex w-9 items-center justify-center text-muted [&_svg]:size-4"
        >
          {leadingIcon}
        </span>
      ) : null}
      {input}
      {trailingSlot ? (
        <span className="absolute inset-y-0 right-1 flex items-center justify-center">{trailingSlot}</span>
      ) : null}
    </div>
  );
});
