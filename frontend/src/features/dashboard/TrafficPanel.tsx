import { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { type Range, useMonitoredTraffic, useMonitoredTrend } from "../../api/queries";
import type { MonitoredPort } from "../../api/types";
import { ChartTooltip, LegendKey } from "../../components/charts";
import { niceMax, SERIES, timeTick } from "../../lib/chart";
import { Panel, Segmented } from "../../components/Panel";
import { ErrorState, Loading } from "../../components/States";
import { fmtBps, fmtPct } from "../../lib/format";

const RANGES = [
  { value: "6h", label: "6시간" },
  { value: "24h", label: "24시간" },
  { value: "7d", label: "7일" },
] as const;
const RANGE_MS = { "6h": 6 * 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 };
const NAMES = { in_bps: "수신", out_bps: "송신" };
const GROUP_LABEL = { wired: "유선", wireless: "무선" };

function PortCard({
  port,
  points,
  yMax,
  range,
}: {
  port: MonitoredPort | undefined;
  points: { t: number; in_bps: number | null; out_bps: number | null }[];
  yMax: number;
  range: Range;
}) {
  const down = port?.status != null && port.status.toLowerCase() !== "up";
  return (
    <div className="min-w-0 rounded border border-line bg-panel-2/40 p-3">
      <div className="flex items-baseline gap-2">
        <h3 className="text-sm font-semibold">{port?.label}</h3>
        <span className="truncate text-xs text-ink-3">
          {port?.device_name} {port?.port_name}
        </span>
        {down ? (
          <span className="ml-auto text-xs font-semibold text-critical">링크 다운</span>
        ) : (
          <span className="ml-auto text-xs text-ink-3">사용률 {fmtPct(port?.utilization_pct)}</span>
        )}
      </div>
      <div className="mt-1 flex gap-4 text-sm tabular-nums">
        <span>
          <span className="text-xs text-ink-3">수신 </span>
          <span className="font-semibold">{fmtBps(port?.in_bps)}</span>
        </span>
        <span>
          <span className="text-xs text-ink-3">송신 </span>
          <span className="font-semibold">{fmtBps(port?.out_bps)}</span>
        </span>
      </div>
      <div className="mt-2 h-24" role="img" aria-label={`${port?.label ?? ""} 트래픽 추이`}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={points} margin={{ top: 2, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              scale="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={timeTick(RANGE_MS[range])}
              tickLine={false}
              axisLine={false}
              minTickGap={36}
            />
            <YAxis
              width={64}
              domain={[0, yMax]}
              ticks={[0, yMax / 2, yMax]}
              tickLine={false}
              axisLine={false}
              tickCount={3}
              tickFormatter={(v: number) => fmtBps(v)}
            />
            <Tooltip
              content={(p) => <ChartTooltip {...p} format={fmtBps} names={NAMES} />}
              cursor={{ stroke: "var(--ink-3)", strokeWidth: 1 }}
            />
            <Area
              dataKey="in_bps"
              stroke={SERIES.a}
              fill={SERIES.a}
              fillOpacity={0.12}
              strokeWidth={2}
              isAnimationActive={false}
            />
            <Area
              dataKey="out_bps"
              stroke={SERIES.b}
              fill={SERIES.b}
              fillOpacity={0.08}
              strokeWidth={2}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function TrafficPanel() {
  const [range, setRange] = useState<Range>("24h");
  const latest = useMonitoredTraffic();
  const trend = useMonitoredTrend(range);

  const series = useMemo(
    () =>
      (trend.data?.data.series ?? []).map((s) => ({
        label: s.label,
        points: s.points.map((p) => ({
          t: new Date(p.ts).getTime(),
          in_bps: p.in_bps,
          out_bps: p.out_bps,
        })),
      })),
    [trend.data],
  );
  // Small multiples share one y-scale so the four links compare honestly.
  const yMax = useMemo(
    () =>
      niceMax(
        Math.max(
          0,
          ...series.flatMap((s) => s.points.map((p) => Math.max(p.in_bps ?? 0, p.out_bps ?? 0))),
        ),
      ),
    [series],
  );
  const ports = latest.data?.data.ports ?? [];
  const totals = latest.data?.data.totals;

  return (
    <Panel
      title="코어 트래픽"
      hint="DC1, DC2 코어 업링크"
      asOf={latest.data?.meta.data_as_of}
      actions={<Segmented label="기간" value={range} options={RANGES} onChange={setRange} />}
    >
      <div className="mb-3 flex flex-wrap items-center gap-x-6 gap-y-2">
        {(["wired", "wireless"] as const).map((g) => (
          <div key={g} className="text-sm tabular-nums">
            <span className="text-xs text-ink-2">{GROUP_LABEL[g]} 합계 </span>
            <span className="font-semibold">{fmtBps(totals?.[g].in_bps)}</span>
            <span className="text-ink-3"> 수신, </span>
            <span className="font-semibold">{fmtBps(totals?.[g].out_bps)}</span>
            <span className="text-ink-3"> 송신</span>
          </div>
        ))}
        <div className="ml-auto flex gap-3">
          <LegendKey color={SERIES.a} label="수신 (In)" />
          <LegendKey color={SERIES.b} label="송신 (Out)" />
        </div>
      </div>
      {latest.isPending || trend.isPending ? (
        <Loading className="h-64" />
      ) : latest.isError ? (
        <ErrorState error={latest.error} className="h-64" />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {ports.map((p) => (
            <PortCard
              key={`${p.device_name}-${p.port_name}`}
              port={p}
              points={series.find((s) => s.label === p.label)?.points ?? []}
              yMax={yMax}
              range={range}
            />
          ))}
        </div>
      )}
    </Panel>
  );
}
