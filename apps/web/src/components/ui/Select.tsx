import { forwardRef, type ReactNode, type SelectHTMLAttributes } from "react";
import { ChevronDown } from "lucide-react";
import { cn } from "./cn";

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  invalid?: boolean;
  wrapperClassName?: string;
  /** Optional control rendered before the chevron (rare); usually leave empty. */
  children?: ReactNode;
}

const BASE =
  "h-9 w-full appearance-none rounded-lg border bg-surface pl-3 pr-9 text-sm text-text shadow-xs transition-colors duration-150 disabled:cursor-not-allowed disabled:bg-raised disabled:text-muted disabled:opacity-70";

/** Native select — keeps mobile pickers and keyboard behaviour intact. */
export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  { invalid = false, className, wrapperClassName, children, ...rest },
  ref,
) {
  const ariaInvalid = rest["aria-invalid"];
  const isInvalid = invalid || ariaInvalid === true || ariaInvalid === "true";

  return (
    <div className={cn("relative", wrapperClassName)}>
      <select
        ref={ref}
        {...rest}
        aria-invalid={isInvalid ? true : undefined}
        className={cn(
          BASE,
          isInvalid ? "border-danger hover:border-danger" : "border-control hover:border-text/70",
          className,
        )}
      >
        {children}
      </select>
      <ChevronDown
        aria-hidden="true"
        className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
      />
    </div>
  );
});
