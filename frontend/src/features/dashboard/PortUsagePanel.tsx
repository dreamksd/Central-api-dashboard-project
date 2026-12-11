import { useMemo } from "react";
import { Link } from "react-router";
import { usePortUsage } from "../../api/queries";
import { Panel } from "../../components/Panel";
import { ErrorState, Loading } from "../../components/States";
import { fmtNum, fmtPct } from "../../lib/format";

const ROLE_LABEL: Record<string, string> = { core: "코어", aggregation: "AGG", access: "ACC" };

function Meter({ pct, label }: { pct: number; label: string }) {
  return (
    <div
      className="h-2 w-full overflow-hidden rounded-full bg-panel-2"
      role="meter"
      aria-valuenow={pct}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
    >
      <div
        className="h-full rounded-full bg-series-1"
        style={{ width: `${Math.min(100, pct)}%` }}
      />
    </div>
  );
}

export function PortUsagePanel() {
  const q = usePortUsage();
  const items = useMemo(() => q.data?.data ?? [], [q.data]);
  const byRole = useMemo(
    () =>
      ["core", "aggregation", "access"].map((role) => {
        const rows = items.filter((i) => i.switch_role === role);
        const total = rows.reduce((a, r) => a + r.total_ports, 0);
        const active = rows.reduce((a, r) => a + r.active_ports, 0);
        return {
          role,
          switches: rows.length,
          total,
          active,
          pct: total ? (100 * active) / total : 0,
        };
      }),
    [items],
  );
  const top = items.slice(0, 6);
  const summary = q.data?.meta.summary;

  return (
    <Panel
      title="스위치 포트 사용"
      hint="물리 포트 기준"
      asOf={q.data?.meta.data_as_of}
      staleAfterS={2 * 3600}
    >
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : (
        <div className="space-y-4">
          <div className="flex items-baseline gap-2">
            <span className="text-2xl font-semibold tabular-nums">
              {fmtPct(summary?.utilization_pct)}
            </span>
            <span className="text-xs text-ink-3">
              전체 {fmtNum(summary?.total_ports)}포트 중 {fmtNum(summary?.active_ports)} 사용
            </span>
          </div>
          <div className="space-y-2">
            {byRole.map((r) => (
              <div
                key={r.role}
                className="grid grid-cols-[3.5rem_1fr_7.5rem] items-center gap-3 text-sm"
              >
                <span className="text-ink-2">{ROLE_LABEL[r.role]}</span>
                <Meter pct={r.pct} label={`${ROLE_LABEL[r.role]} 포트 사용률`} />
                <span className="text-right text-xs text-ink-3 tabular-nums">
                  <span className="font-semibold text-ink">{fmtPct(r.pct)}</span> {fmtNum(r.active)}
                  /{fmtNum(r.total)}
                </span>
              </div>
            ))}
          </div>
          <div>
            <h3 className="mb-1.5 text-xs font-medium text-ink-2">사용률 높은 스위치</h3>
            <ul className="space-y-1">
              {top.map((s) => (
                <li key={s.serial}>
                  <Link
                    to={`/devices/${encodeURIComponent(s.serial)}`}
                    className="grid grid-cols-[1fr_5rem_3rem] items-center gap-3 rounded px-1 py-0.5 text-sm hover:bg-panel-2"
                  >
                    <span className="truncate">{s.name}</span>
                    <Meter pct={s.utilization_pct} label={`${s.name} 포트 사용률`} />
                    <span className="text-right text-xs font-semibold tabular-nums">
                      {fmtPct(s.utilization_pct, 0)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </Panel>
  );
}
