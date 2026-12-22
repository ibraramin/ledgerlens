import type { ReactNode } from "react";
import { Link, type LinkProps } from "react-router-dom";
import { cn } from "../../components/ui";

export type LinkButtonVariant = "primary" | "secondary" | "outline" | "ghost";
export type LinkButtonSize = "sm" | "md" | "lg";

export interface LinkButtonProps extends LinkProps {
  variant?: LinkButtonVariant;
  size?: LinkButtonSize;
  leftIcon?: ReactNode;
  rightIcon?: ReactNode;
  className?: string;
  children?: ReactNode;
}

// Mirrors the Button primitive's classes so a navigation link sits flush beside
// buttons in a PageHeader without editing the shared component.
const BASE =
  "relative inline-flex select-none items-center justify-center gap-2 whitespace-nowrap rounded-lg font-medium tracking-[-0.005em] no-underline transition-[background-color,border-color,color,box-shadow,transform] duration-150 active:translate-y-px";

const VARIANTS: Record<LinkButtonVariant, string> = {
  primary: "bg-accent text-accent-fg shadow-xs hover:bg-accent-hover",
  secondary: "border border-control bg-surface text-text shadow-xs hover:bg-raised",
  outline: "border border-control bg-transparent text-text hover:bg-raised",
  ghost: "bg-transparent text-text hover:bg-raised",
};

const SIZES: Record<LinkButtonSize, string> = {
  sm: "h-8 min-w-8 px-3 text-[0.8125rem] leading-none [&_svg]:size-3.5",
  md: "h-9 min-w-9 px-3.5 text-sm leading-none [&_svg]:size-4",
  lg: "h-11 min-w-11 px-5 text-[0.9375rem] leading-none [&_svg]:size-[1.125rem]",
};

export function LinkButton({
  variant = "primary",
  size = "md",
  leftIcon,
  rightIcon,
  className,
  children,
  ...rest
}: LinkButtonProps) {
  return (
    <Link className={cn(BASE, VARIANTS[variant], SIZES[size], className)} {...rest}>
      {leftIcon ? (
        <span aria-hidden="true" className="inline-flex shrink-0 items-center">
          {leftIcon}
        </span>
      ) : null}
      <span className="inline-flex items-center">{children}</span>
      {rightIcon ? (
        <span aria-hidden="true" className="inline-flex shrink-0 items-center">
          {rightIcon}
        </span>
      ) : null}
    </Link>
  );
}
