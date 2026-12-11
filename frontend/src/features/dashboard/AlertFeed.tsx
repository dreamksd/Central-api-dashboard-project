import { useState } from "react";
import { Link } from "react-router";
import { useAlertSummary, useAlerts } from "../../api/queries";
import type { Severity } from "../../api/types";
import { Panel } from "../../components/Panel";
import { SeverityLabel } from "../../components/Status";
import { SEVERITY_COLOR } from "../../lib/severity";
import { Empty, ErrorState, Loading } from "../../components/States";
import { fmtAgo } from "../../lib/format";
import { SEVERITIES, SEVERITY_LABEL } from "../../lib/labels";

export function SeverityFilter({
  value,
  onChange,
  counts,
}: {
  value: Severity[];
  onChange: (v: Severity[]) => void;
  counts?: Record<Severity, number>;
}) {
  const toggle = (s: Severity) =>
    onChange(value.includes(s) ? value.filter((x) => x !== s) : [...value, s]);
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label="심각도 필터">
      {SEVERITIES.map((s) => {
        const on = value.length === 0 || value.includes(s);
        return (
          <button
            key={s}
            type="button"
            aria-pressed={value.includes(s)}
            onClick={() => toggle(s)}
            className={`rounded border px-2 py-0.5 text-xs tabular-nums ${
              on
                ? `border-line bg-panel-2 font-semibold ${SEVERITY_COLOR[s]}`
                : "border-transparent text-ink-3"
            }`}
          >
            {SEVERITY_LABEL[s]} {counts ? counts[s] : ""}
          </button>
        );
      })}
    </div>
  );
}

export function AlertFeed() {
  const [severity, setSeverity] = useState<Severity[]>([]);
  const summary = useAlertSummary();
  const q = useAlerts({ severity, status: "active", limit: 100 });
  const items = q.data?.data ?? [];

  return (
    <Panel
      title="실시간 알람"
      hint={q.data?.meta.total != null ? `활성 ${q.data.meta.total}건` : undefined}
      asOf={q.data?.meta.data_as_of}
      staleAfterS={300}
      className="h-full"
      bodyClassName="flex flex-col p-0"
    >
      <div className="border-b border-line px-4 py-2">
        <SeverityFilter
          value={severity}
          onChange={setSeverity}
          counts={summary.data?.data.active}
        />
      </div>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : items.length === 0 ? (
        <Empty>
          {severity.length ? "선택한 심각도의 활성 알람이 없습니다" : "활성 알람이 없습니다"}
        </Empty>
      ) : (
        <ol className="min-h-0 flex-1 divide-y divide-line overflow-y-auto" aria-live="polite">
          {items.map((a) => (
            <li key={a.id} className="px-4 py-2.5">
              <div className="flex items-center gap-2">
                <SeverityLabel severity={a.severity} compact />
                {a.device ? (
                  <Link
                    to={`/devices/${encodeURIComponent(a.device.serial)}`}
                    className="truncate text-sm font-semibold hover:underline"
                  >
                    {a.device.name}
                  </Link>
                ) : (
                  <span className="truncate text-sm font-semibold text-ink-2">
                    {a.site?.name ?? "네트워크"}
                  </span>
                )}
                <time className="ml-auto shrink-0 text-xs text-ink-3" dateTime={a.raised_at}>
                  {fmtAgo(a.raised_at)}
                </time>
              </div>
              <p className="mt-0.5 line-clamp-2 text-[13px] leading-snug text-ink-2">
                {a.summary ?? a.alert_type}
              </p>
            </li>
          ))}
        </ol>
      )}
      <Link
        to="/alerts"
        className="border-t border-line px-4 py-2 text-center text-xs text-ink-2 hover:text-ink"
      >
        전체 알람 기록 보기
      </Link>
    </Panel>
  );
}
