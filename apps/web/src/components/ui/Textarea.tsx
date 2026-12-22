import { forwardRef, type TextareaHTMLAttributes } from "react";
import { cn } from "./cn";

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  invalid?: boolean;
}

const BASE =
  "min-h-24 w-full resize-y rounded-lg border bg-surface px-3 py-2 text-sm leading-relaxed text-text shadow-xs transition-colors duration-150 placeholder:text-muted disabled:cursor-not-allowed disabled:bg-raised disabled:text-muted disabled:opacity-70";

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { invalid = false, className, rows = 3, ...rest },
  ref,
) {
  const ariaInvalid = rest["aria-invalid"];
  const isInvalid = invalid || ariaInvalid === true || ariaInvalid === "true";

  return (
    <textarea
      ref={ref}
      rows={rows}
      {...rest}
      aria-invalid={isInvalid ? true : undefined}
      className={cn(
        BASE,
        isInvalid ? "border-danger hover:border-danger" : "border-control hover:border-text/70",
        className,
      )}
    />
  );
});
