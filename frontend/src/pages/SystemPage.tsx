import { usePollerStatus } from "../api/queries";
import { Panel } from "../components/Panel";
import { ErrorState, Loading } from "../components/States";
import { fmtAgo, fmtDateTime, fmtDuration, fmtNum } from "../lib/format";

const JOB_LABEL: Record<string, string> = {
  poll_sites: "사이트 상태",
  poll_devices: "장비 상태",
  poll_alerts: "알람",
  poll_clients: "클라이언트 수",
  poll_traffic: "코어 트래픽",
  poll_all_ports: "전체 포트",
  poll_apps: "애플리케이션",
  retention: "오래된 데이터 정리",
};

const STATUS_STYLE: Record<string, string> = {
  success: "text-good",
  partial: "text-warning",
  failed: "text-critical",
  skipped: "text-ink-3",
  running: "text-series-1",
};
const STATUS_LABEL: Record<string, string> = {
  success: "성공",
  partial: "일부 실패",
  failed: "실패",
  skipped: "건너뜀",
  running: "실행 중",
};

export function SystemPage() {
  const q = usePollerStatus();
  if (q.isPending) return <Loading className="h-64" />;
  if (q.isError) return <ErrorState error={q.error} className="h-64" />;
  const { mode, jobs, api_usage: u } = q.data.data;
  const quotaPct =
    u.quota_limit && u.quota_remaining != null ? (100 * u.quota_remaining) / u.quota_limit : null;

  return (
    <div className="grid gap-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          {
            label: "수집 모드",
            value: mode === "mock" ? "Mock (가상 데이터)" : "운영 (HPE Central)",
            warn: mode === "mock",
          },
          { label: "최근 1시간 API 호출", value: `${fmtNum(u.calls_last_hour)}회` },
          {
            label: "최근 1시간 속도 제한(429)",
            value: `${fmtNum(u.rate_limited_last_hour)}회`,
            warn: u.rate_limited_last_hour > 0,
          },
          {
            label: "시간당 API 한도 잔여",
            value:
              quotaPct == null
                ? "헤더 없음"
                : `${fmtNum(u.quota_remaining)} / ${fmtNum(u.quota_limit)} (${quotaPct.toFixed(0)}%)`,
            warn: quotaPct != null && quotaPct < 20,
          },
        ].map((c) => (
          <div key={c.label} className="rounded-md border border-line bg-panel px-4 py-3">
            <div className="text-xs text-ink-3">{c.label}</div>
            <div className={`mt-0.5 text-lg font-semibold ${c.warn ? "text-warning" : ""}`}>
              {c.value}
            </div>
          </div>
        ))}
      </div>
      <Panel title="수집 작업" hint="HPE Central 읽기 전용 수집기 (GET만 사용)" bodyClassName="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">작업</th>
                <th className="px-3 py-2 font-medium">주기</th>
                <th className="px-3 py-2 font-medium">최근 결과</th>
                <th className="px-3 py-2 font-medium">마지막 성공</th>
                <th className="px-3 py-2 text-right font-medium">소요</th>
                <th className="px-3 py-2 text-right font-medium">API 호출</th>
                <th className="px-3 py-2 font-medium">다음 실행</th>
                <th className="px-4 py-2 font-medium">오류</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {jobs.map((j) => (
                <tr key={j.job_name} className="align-top">
                  <td className="px-4 py-2 font-medium">
                    {JOB_LABEL[j.job_name] ?? j.job_name}
                    <div className="text-xs font-normal text-ink-3">{j.job_name}</div>
                  </td>
                  <td className="px-3 py-2 text-ink-2">
                    {j.interval_s ? fmtDuration(j.interval_s) : "매일"}
                  </td>
                  <td
                    className={`px-3 py-2 font-medium ${STATUS_STYLE[j.last_status ?? ""] ?? "text-ink-3"}`}
                  >
                    {j.last_status ? (STATUS_LABEL[j.last_status] ?? j.last_status) : "기록 없음"}
                    {j.stale && <div className="text-xs font-semibold text-warning">수집 지연</div>}
                  </td>
                  <td className="px-3 py-2 text-ink-2" title={fmtDateTime(j.last_success_at)}>
                    {fmtAgo(j.last_success_at)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-ink-2">
                    {j.last_duration_ms != null
                      ? `${(j.last_duration_ms / 1000).toFixed(1)}초`
                      : "–"}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {fmtNum(j.api_calls)}
                    {j.rate_limited_count ? (
                      <span className="ml-1 text-xs text-warning">429×{j.rate_limited_count}</span>
                    ) : null}
                  </td>
                  <td className="px-3 py-2 text-xs text-ink-3">{fmtDateTime(j.next_run_at)}</td>
                  <td className="max-w-xs px-4 py-2 text-xs text-critical">{j.last_error ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
