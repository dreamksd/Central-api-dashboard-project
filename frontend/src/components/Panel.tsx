import type { ReactNode } from "react";
import { Freshness } from "./Freshness";

interface PanelProps {
  title: string;
  /** Short context for the title, e.g. the time window. */
  hint?: string;
  asOf?: string | null;
  staleAfterS?: number;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}

export function Panel({
  title,
  hint,
  asOf,
  staleAfterS,
  actions,
  children,
  className = "",
  bodyClassName = "",
}: PanelProps) {
  return (
    <section
      className={`flex min-w-0 flex-col rounded-md border border-line bg-panel ${className}`}
    >
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line px-4 py-2.5">
        <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
        {hint && <span className="text-xs text-ink-3">{hint}</span>}
        <div className="ml-auto flex items-center gap-3">
          {actions}
          {asOf !== undefined && <Freshness asOf={asOf} staleAfterS={staleAfterS} />}
        </div>
      </header>
      <div className={`min-h-0 flex-1 p-4 ${bodyClassName}`}>{children}</div>
    </section>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="flex rounded border border-line p-0.5 text-xs"
    >
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={`rounded-sm px-2 py-0.5 ${
            value === o.value ? "bg-panel-2 font-semibold text-ink" : "text-ink-3 hover:text-ink"
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
