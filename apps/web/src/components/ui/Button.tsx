import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { LoaderCircle } from "lucide-react";
import { cn } from "./cn";

export type ButtonVariant = "primary" | "secondary" | "outline" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Shows a spinner, sets aria-busy and blocks double submission. */
  loading?: boolean;
  /** Progress wording shown while loading, e.g. "Signing in…". Defaults to the children. */
  loadingLabel?: string;
  leftIcon?: ReactNode;
  rightIcon?: ReactNode;
  fullWidth?: boolean;
}

const BASE =
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-lg font-medium tracking-[-0.005em] transition-[background-color,border-color,color,box-shadow,transform] duration-150 active:translate-y-px disabled:pointer-events-none disabled:active:translate-y-0 aria-busy:cursor-progress";

const DISABLED_MUTED = "disabled:text-muted disabled:shadow-none disabled:opacity-100";
const DISABLED_FILLED = `disabled:border disabled:border-border disabled:bg-raised ${DISABLED_MUTED}`;

const VARIANTS: Record<ButtonVariant, string> = {
  primary: `bg-accent text-accent-fg shadow-xs hover:bg-accent-hover ${DISABLED_FILLED}`,
  secondary: `border border-control bg-surface text-text shadow-xs hover:bg-raised disabled:border-border disabled:bg-raised ${DISABLED_MUTED}`,
  outline: `border border-control bg-transparent text-text hover:bg-raised disabled:border-border disabled:bg-transparent ${DISABLED_MUTED}`,
  ghost: `bg-transparent text-text hover:bg-raised disabled:bg-transparent ${DISABLED_MUTED}`,
  danger: `bg-danger text-danger-fg shadow-xs hover:bg-danger-hover ${DISABLED_FILLED}`,
};

const SIZES: Record<ButtonSize, string> = {
  sm: "h-8 min-w-8 px-3 text-[0.8125rem] leading-none [&_svg]:size-3.5",
  md: "h-9 min-w-9 px-3.5 text-sm leading-none [&_svg]:size-4",
  lg: "h-11 min-w-11 px-5 text-[0.9375rem] leading-none [&_svg]:size-[1.125rem]",
};

/**
 * Console button. Defaults to type="button" so it never submits a form by
 * accident — pass type="submit" for form submission. Focus styling comes from
 * the global :focus-visible rule (2px accent outline with offset).
 */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = "primary",
    size = "md",
    loading = false,
    loadingLabel,
    leftIcon,
    rightIcon,
    fullWidth = false,
    className,
    children,
    disabled,
    type = "button",
    ...rest
  },
  ref,
) {
  const isDisabled = disabled || loading;
  const text = loading && loadingLabel ? loadingLabel : children;

  return (
    <button
      ref={ref}
      type={type}
      className={cn(BASE, VARIANTS[variant], SIZES[size], fullWidth && "w-full", className)}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? (
        <LoaderCircle aria-hidden="true" className="animate-spin motion-reduce:animate-none" />
      ) : leftIcon ? (
        <span aria-hidden="true" className="inline-flex shrink-0 items-center">
          {leftIcon}
        </span>
      ) : null}
      {text !== undefined && text !== null && text !== false ? (
        <span className="inline-flex items-center">{text}</span>
      ) : loading ? (
        <span className="sr-only">Loading</span>
      ) : null}
      {!loading && rightIcon ? (
        <span aria-hidden="true" className="inline-flex shrink-0 items-center">
          {rightIcon}
        </span>
      ) : null}
    </button>
  );
});
