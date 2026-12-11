import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import { type Range, useDevice, usePortTraffic, useSwitchPorts } from "../api/queries";
import type { DeviceDetail } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { ChartTooltip, LegendKey } from "../components/charts";
import { SERIES, timeTick } from "../lib/chart";
import { Panel, Segmented } from "../components/Panel";
import { SeverityLabel, StatusLabel } from "../components/Status";
import { Empty, ErrorState, Loading } from "../components/States";
import { fmtAgo, fmtBps, fmtDateTime, fmtDuration, fmtNum } from "../lib/format";
import { CLASS_LABEL, STATUS_LABEL } from "../lib/labels";

const RANGES = [
  { value: "6h", label: "6시간" },
  { value: "24h", label: "24시간" },
  { value: "7d", label: "7일" },
] as const;
const RANGE_MS = { "6h": 6 * 3600e3, "24h": 86400e3, "7d": 7 * 86400e3 };

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs text-ink-3">{label}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

/** Admin-only: override the auto (name-regex) classification. Writes the dashboard DB only. */
function RoleOverride({ d }: { d: DeviceDetail }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api.put(`/devices/${encodeURIComponent(d.serial)}/role`, body),
    onSuccess: () => qc.invalidateQueries(),
  });
  if (d.device_type === "ap") return null;
  const options =
    d.device_type === "switch"
      ? [
          ["core", "코어"],
          ["aggregation", "AGG"],
          ["access", "ACC"],
        ]
      : [
          ["ubt", "UBT"],
          ["wireless", "WLC"],
        ];
  const key = d.device_type === "switch" ? "switch_role" : "gateway_role";
  return (
    <div className="flex items-center gap-2 text-sm">
      <select
        aria-label="역할 지정"
        className="rounded border border-line bg-bg px-2 py-1"
        defaultValue=""
        disabled={m.isPending}
        onChange={(e) => e.target.value && m.mutate({ [key]: e.target.value })}
      >
        <option value="">역할 수동 지정</option>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      {d.role_source === "manual" && (
        <button
          type="button"
          className="rounded border border-line px-2 py-1 hover:bg-panel-2"
          onClick={() => m.mutate({ reset_to_auto: true })}
        >
          자동 분류로 되돌리기
        </button>
      )}
      {m.isError && <span className="text-critical">변경하지 못했습니다</span>}
    </div>
  );
}

function PortTraffic({ serial, port }: { serial: string; port: string }) {
  const [range, setRange] = useState<Range>("24h");
  const q = usePortTraffic(serial, port, range);
  const points = useMemo(
    () =>
      (q.data?.data.series ?? []).map((p) => ({
        t: new Date(p.ts).getTime(),
        in_bps: p.in_bps,
        out_bps: p.out_bps,
      })),
    [q.data],
  );
  return (
    <Panel
      title={`${port} 트래픽`}
      actions={
        <>
          <LegendKey color={SERIES.a} label="수신" />
          <LegendKey color={SERIES.b} label="송신" />
          <Segmented label="기간" value={range} options={RANGES} onChange={setRange} />
        </>
      }
    >
      {q.isPending ? (
        <Loading className="h-48" />
      ) : points.length === 0 ? (
        <Empty className="h-48">이 포트는 트래픽 수집 대상이 아닙니다 (모니터링 포트만 수집)</Empty>
      ) : (
        <div className="h-48">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={points} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} />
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
                width={76}
                tickLine={false}
                axisLine={false}
                tickFormatter={(v: number) => fmtBps(v)}
              />
              <Tooltip
                content={(p) => (
                  <ChartTooltip
                    {...p}
                    format={fmtBps}
                    names={{ in_bps: "수신", out_bps: "송신" }}
                  />
                )}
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
      )}
    </Panel>
  );
}

export function DeviceDetailPage() {
  const { serial = "" } = useParams();
  const { state } = useAuth();
  const q = useDevice(serial);
  const isSwitch = q.data?.data.device_type === "switch";
  const ports = useSwitchPorts(serial, isSwitch);
  const [port, setPort] = useState<string | null>(null);

  if (q.isPending) return <Loading className="h-64" />;
  if (q.isError) return <ErrorState error={q.error} className="h-64" />;
  const d = q.data.data;

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/devices" className="text-sm text-ink-2 hover:text-ink">
          장비 목록
        </Link>
        <span className="text-ink-3" aria-hidden>
          /
        </span>
        <h1 className="text-xl font-semibold tracking-tight">{d.name}</h1>
        <StatusLabel status={d.status} />
        {d.status === "down" && d.status_changed_at && (
          <span className="text-sm text-critical">{fmtDateTime(d.status_changed_at)}부터 장애</span>
        )}
        <div className="ml-auto">{state.user?.role === "admin" && <RoleOverride d={d} />}</div>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <Panel title="장비 정보" className="lg:col-span-2">
          <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
            <Field label="종류">
              {CLASS_LABEL[d.device_class]}
              {d.role_source === "manual" && (
                <span className="ml-1 text-xs text-ink-3">(수동 지정)</span>
              )}
            </Field>
            <Field label="사이트">{d.site?.name ?? "–"}</Field>
            <Field label="건물/층">
              {[d.building, d.floor && `${d.floor}층`].filter(Boolean).join(" ") || "–"}
            </Field>
            <Field label="IP">{d.ip_address ?? "–"}</Field>
            <Field label="모델">{d.model ?? "–"}</Field>
            <Field label="펌웨어">{d.firmware ?? "–"}</Field>
            <Field label="시리얼">{d.serial}</Field>
            <Field label="가동 시간">{fmtDuration(d.uptime_s)}</Field>
            <Field label="마지막 확인">{fmtAgo(d.last_seen_at)}</Field>
            <Field label="클라이언트">{fmtNum(d.client_count)}</Field>
            {d.port_summary && (
              <Field label="포트 사용">
                {fmtNum(d.port_summary.active)} / {fmtNum(d.port_summary.total)}
              </Field>
            )}
          </dl>
        </Panel>
        <Panel title="상태 변경 기록" bodyClassName="p-0">
          {d.recent_events.length === 0 ? (
            <Empty>기록된 상태 변경이 없습니다</Empty>
          ) : (
            <ol className="max-h-56 divide-y divide-line overflow-y-auto">
              {d.recent_events.map((e) => (
                <li key={e.occurred_at} className="flex items-center gap-2 px-4 py-1.5 text-sm">
                  <span
                    className={e.new_status === "down" ? "font-medium text-critical" : "text-ink"}
                  >
                    {STATUS_LABEL[e.new_status] ?? e.new_status}
                  </span>
                  <span className="text-xs text-ink-3">
                    {e.old_status ? `${STATUS_LABEL[e.old_status] ?? e.old_status}에서` : ""}
                  </span>
                  <time className="ml-auto text-xs text-ink-3">{fmtDateTime(e.occurred_at)}</time>
                </li>
              ))}
            </ol>
          )}
        </Panel>
      </div>

      {d.active_alerts.length > 0 && (
        <Panel title="활성 알람" hint={`${d.active_alerts.length}건`} bodyClassName="p-0">
          <ul className="divide-y divide-line">
            {d.active_alerts.map((a) => (
              <li key={a.id} className="flex items-center gap-3 px-4 py-2 text-sm">
                <SeverityLabel severity={a.severity} />
                <span className="min-w-0 flex-1 truncate">{a.summary}</span>
                <time className="text-xs text-ink-3">{fmtDateTime(a.raised_at)}</time>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {isSwitch && port && <PortTraffic serial={serial} port={port} />}

      {isSwitch && (
        <Panel
          title="포트"
          hint={ports.data ? `${ports.data.data.length}개` : undefined}
          bodyClassName="p-0"
        >
          {ports.isPending ? (
            <Loading />
          ) : ports.isError ? (
            <ErrorState error={ports.error} />
          ) : (
            <div className="max-h-[520px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-panel text-left text-xs text-ink-3">
                  <tr className="border-b border-line">
                    <th className="px-4 py-2 font-medium">포트</th>
                    <th className="px-3 py-2 font-medium">상태</th>
                    <th className="px-3 py-2 font-medium">속도</th>
                    <th className="px-3 py-2 font-medium">설명</th>
                    <th className="px-3 py-2 font-medium">인접 장비</th>
                    <th className="px-3 py-2 text-right font-medium">수신</th>
                    <th className="px-4 py-2 text-right font-medium">송신</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {ports.data.data.map((p) => {
                    const up = p.oper_status?.toLowerCase() === "up";
                    return (
                      <tr
                        key={p.port_name}
                        className={`hover:bg-panel-2 ${port === p.port_name ? "bg-panel-2" : ""}`}
                      >
                        <td className="px-4 py-1">
                          <button
                            type="button"
                            className="font-medium tabular-nums hover:underline"
                            onClick={() => setPort(p.port_name)}
                          >
                            {p.port_name}
                          </button>
                          {p.is_uplink && <span className="ml-2 text-xs text-ink-3">업링크</span>}
                        </td>
                        <td className={`px-3 py-1 ${up ? "text-good" : "text-ink-3"}`}>
                          {up ? "Up" : (p.oper_status ?? "–")}
                        </td>
                        <td className="px-3 py-1 tabular-nums text-ink-2">
                          {p.speed_mbps ? `${fmtNum(p.speed_mbps / 1000)}G` : "–"}
                        </td>
                        <td className="px-3 py-1 text-ink-2">{p.description || "–"}</td>
                        <td className="px-3 py-1 text-ink-2">{p.neighbour ?? "–"}</td>
                        <td className="px-3 py-1 text-right tabular-nums">
                          {p.in_bps != null ? fmtBps(p.in_bps) : "–"}
                        </td>
                        <td className="px-4 py-1 text-right tabular-nums">
                          {p.out_bps != null ? fmtBps(p.out_bps) : "–"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}
    </div>
  );
}
