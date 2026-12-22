import type { ReactNode } from "react";
import { cn } from "./cn";

export interface PageHeaderProps {
  /** The page's single <h1>. */
  title: string;
  description?: ReactNode;
  /** Right-aligned primary actions. Keep to one primary button per region. */
  actions?: ReactNode;
  /** Optional breadcrumb trail (pass a <nav aria-label="Breadcrumb">…). */
  breadcrumb?: ReactNode;
  /** Small label above the title, e.g. the section or record type. */
  eyebrow?: ReactNode;
  className?: string;
}

export function PageHeader({ title, description, actions, breadcrumb, eyebrow, className }: PageHeaderProps) {
  return (
    <header className={cn("mb-6", className)}>
      {breadcrumb ? <div className="mb-3 text-[0.8125rem] leading-5 text-muted">{breadcrumb}</div> : null}
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="min-w-0 max-w-3xl">
          {eyebrow ? (
            <p className="mb-1.5 text-xs font-semibold uppercase tracking-[0.14em] text-accent">{eyebrow}</p>
          ) : null}
          <h1 className="text-[1.625rem] font-semibold leading-tight tracking-[-0.022em] text-text sm:text-[1.75rem]">
            {title}
          </h1>
          {description ? (
            <p className="mt-1.5 text-[0.9375rem] leading-6 text-muted">{description}</p>
          ) : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
    </header>
  );
}
