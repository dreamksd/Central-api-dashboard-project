import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { type Range, useClientsCurrent, useClientsTrend } from "../../api/queries";
import { ChartTooltip } from "../../components/charts";
import { SERIES, timeTick } from "../../lib/chart";
import { Panel, Segmented } from "../../components/Panel";
import { ErrorState, Loading } from "../../components/States";
import { fmtNum } from "../../lib/format";

const RANGES = [
  { value: "6h", label: "6시간" },
  { value: "24h", label: "24시간" },
  { value: "7d", label: "7일" },
] as const;
const RANGE_MS = { "6h": 6 * 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 };
const NAMES = { wired: "유선", wireless: "무선" };

export function ClientsPanel() {
  const [range, setRange] = useState<Range>("24h");
  const current = useClientsCurrent();
  const trend = useClientsTrend(range);
  const points = useMemo(
    () =>
      (trend.data?.data.series ?? []).map((p) => ({
        t: new Date(p.ts).getTime(),
        wired: p.wired,
        wireless: p.wireless,
      })),
    [trend.data],
  );
  const c = current.data?.data;

  return (
    <Panel
      title="접속 클라이언트"
      bodyClassName="flex flex-col"
      asOf={current.data?.meta.data_as_of}
      actions={<Segmented label="기간" value={range} options={RANGES} onChange={setRange} />}
    >
      <div className="mb-3 flex items-end gap-6">
        {(["wired", "wireless"] as const).map((k) => (
          <div key={k}>
            <div className="flex items-center gap-1.5 text-xs text-ink-2">
              <span
                className="inline-block h-0.5 w-3.5 rounded"
                style={{ background: k === "wired" ? SERIES.a : SERIES.b }}
                aria-hidden
              />
              {NAMES[k]}
            </div>
            <div className="text-2xl font-semibold tabular-nums">{fmtNum(c?.[k])}</div>
          </div>
        ))}
        <div className="ml-auto text-right">
          <div className="text-xs text-ink-3">합계</div>
          <div className="text-lg font-medium text-ink-2 tabular-nums">{fmtNum(c?.total)}</div>
        </div>
      </div>
      {trend.isPending ? (
        <Loading className="h-48" />
      ) : trend.isError ? (
        <ErrorState error={trend.error} className="h-48" />
      ) : (
        <div
          className="min-h-48 flex-1"
          role="img"
          aria-label={`최근 ${range} 유선, 무선 클라이언트 추이`}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={points} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} strokeDasharray="0" />
              <XAxis
                dataKey="t"
                type="number"
                scale="time"
                domain={["dataMin", "dataMax"]}
                tickFormatter={timeTick(RANGE_MS[range])}
                tickLine={false}
                axisLine={false}
                minTickGap={40}
              />
              <YAxis
                width={52}
                tickLine={false}
                axisLine={false}
                tickFormatter={(v: number) => fmtNum(v)}
              />
              <Tooltip
                content={(p) => <ChartTooltip {...p} format={fmtNum} names={NAMES} />}
                cursor={{ stroke: "var(--ink-3)", strokeWidth: 1 }}
              />
              <Line
                dataKey="wired"
                stroke={SERIES.a}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
              <Line
                dataKey="wireless"
                stroke={SERIES.b}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}
