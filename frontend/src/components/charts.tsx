import type { ReactNode } from "react";

interface TooltipRow {
  name?: string | number;
  value?: unknown;
  color?: string;
  dataKey?: unknown;
}

/** Shared tooltip: text in ink tokens, a color swatch carries series identity. */
export function ChartTooltip({
  active,
  payload,
  label,
  format,
  names,
}: {
  active?: boolean;
  payload?: readonly TooltipRow[];
  label?: number | string;
  format: (v: number) => string;
  names?: Record<string, string>;
}): ReactNode {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded border border-line bg-panel px-3 py-2 text-xs shadow-lg">
      <div className="mb-1 text-ink-3">
        {typeof label === "number"
          ? new Date(label).toLocaleString("ko-KR", {
              timeZone: "Asia/Seoul",
              month: "numeric",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              hour12: false,
            })
          : label}
      </div>
      {payload.map((p) => (
        <div key={String(p.dataKey)} className="flex items-center gap-2">
          <span
            className="inline-block h-0.5 w-3 rounded"
            style={{ background: p.color }}
            aria-hidden
          />
          <span className="text-ink-2">{names?.[String(p.dataKey)] ?? p.name}</span>
          <span className="ml-auto pl-3 font-semibold text-ink tabular-nums">
            {typeof p.value === "number" ? format(p.value) : "–"}
          </span>
        </div>
      ))}
    </div>
  );
}

export function LegendKey({ color, label }: { color: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-ink-2">
      <span
        className="inline-block h-0.5 w-3.5 rounded"
        style={{ background: color }}
        aria-hidden
      />
      {label}
    </span>
  );
}
