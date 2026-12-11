import { useState } from "react";
import { Link } from "react-router";
import { useAlertSummary, useAlerts } from "../api/queries";
import type { Severity } from "../api/types";
import { SeverityFilter } from "../features/dashboard/AlertFeed";
import { Panel, Segmented } from "../components/Panel";
import { SeverityLabel } from "../components/Status";
import { Empty, ErrorState, Loading } from "../components/States";
import { fmtDateTime, fmtDuration } from "../lib/format";

const STATUSES = [
  { value: "active", label: "활성" },
  { value: "cleared", label: "해제됨" },
  { value: "all", label: "전체" },
] as const;

export function AlertsPage() {
  const [severity, setSeverity] = useState<Severity[]>([]);
  const [status, setStatus] = useState<"active" | "cleared" | "all">("active");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1] ?? null;
  const summary = useAlertSummary();
  const q = useAlerts({ severity, status, limit: 100, cursor });
  const reset = () => setCursors([null]);

  return (
    <Panel
      title="알람 기록"
      hint={summary.data ? `최근 24시간 발생 ${summary.data.data.last_24h_raised}건` : undefined}
      asOf={q.data?.meta.data_as_of}
      staleAfterS={300}
      bodyClassName="p-0"
    >
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2.5">
        <Segmented
          label="알람 상태"
          value={status}
          options={STATUSES}
          onChange={(v) => {
            setStatus(v);
            reset();
          }}
        />
        <SeverityFilter
          value={severity}
          onChange={(v) => {
            setSeverity(v);
            reset();
          }}
          counts={status === "active" ? summary.data?.data.active : undefined}
        />
        {q.data?.meta.total != null && (
          <span className="ml-auto text-xs text-ink-3">{q.data.meta.total}건</span>
        )}
      </div>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : q.data.data.length === 0 ? (
        <Empty>조건에 맞는 알람이 없습니다</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">심각도</th>
                <th className="px-3 py-2 font-medium">장비</th>
                <th className="px-3 py-2 font-medium">내용</th>
                <th className="px-3 py-2 font-medium">분류</th>
                <th className="px-3 py-2 font-medium">발생</th>
                <th className="px-4 py-2 font-medium">해제</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {q.data.data.map((a) => (
                <tr key={a.id} className="align-top hover:bg-panel-2">
                  <td className="px-4 py-2">
                    <SeverityLabel severity={a.severity} />
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-medium">
                    {a.device ? (
                      <Link
                        to={`/devices/${encodeURIComponent(a.device.serial)}`}
                        className="hover:underline"
                      >
                        {a.device.name}
                      </Link>
                    ) : (
                      <span className="text-ink-3">{a.site?.name ?? "–"}</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-ink-2">{a.summary ?? a.alert_type}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-ink-3">
                    {a.category ?? "–"}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs tabular-nums">
                    {fmtDateTime(a.raised_at)}
                  </td>
                  <td className="whitespace-nowrap px-4 py-2 text-xs tabular-nums text-ink-3">
                    {a.cleared_at
                      ? `${fmtDateTime(a.cleared_at)} (${fmtDuration((new Date(a.cleared_at).getTime() - new Date(a.raised_at).getTime()) / 1000)})`
                      : "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex justify-end gap-2 border-t border-line px-4 py-2 text-sm">
        <button
          type="button"
          className="rounded border border-line px-2.5 py-1 disabled:opacity-40"
          disabled={cursors.length <= 1}
          onClick={() => setCursors((c) => c.slice(0, -1))}
        >
          이전 페이지
        </button>
        <button
          type="button"
          className="rounded border border-line px-2.5 py-1 disabled:opacity-40"
          disabled={!q.data?.meta.next_cursor}
          onClick={() => setCursors((c) => [...c, q.data?.meta.next_cursor ?? null])}
        >
          다음 페이지
        </button>
      </div>
    </Panel>
  );
}
