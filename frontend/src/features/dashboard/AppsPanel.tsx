import { useState } from "react";
import { useAppsTop } from "../../api/queries";
import { HealthLabel } from "../../components/Status";
import { Panel, Segmented } from "../../components/Panel";
import { Empty, ErrorState, Loading } from "../../components/States";
import { fmtBytes, fmtPct } from "../../lib/format";

const WINDOWS = [
  { value: "1h", label: "1시간" },
  { value: "24h", label: "24시간" },
  { value: "7d", label: "7일" },
] as const;

export function AppsPanel() {
  const [window, setWindow] = useState<"1h" | "24h" | "7d">("1h");
  const q = useAppsTop(window, 10);
  const items = q.data?.data.items ?? [];
  // Scale bars to the largest named app; the "Others" bucket is shown as a number only.
  const max = Math.max(
    1,
    ...items.filter((i) => i.app_name !== "Others").map((i) => i.total_bytes),
  );

  return (
    <Panel
      title="애플리케이션 사용량"
      hint={q.data ? `총 ${fmtBytes(q.data.data.total_bytes)}` : undefined}
      asOf={q.data?.meta.data_as_of}
      staleAfterS={1800}
      actions={<Segmented label="기간" value={window} options={WINDOWS} onChange={setWindow} />}
    >
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : items.length === 0 ? (
        <Empty>이 기간에 수집된 애플리케이션 데이터가 없습니다</Empty>
      ) : (
        <table className="w-full text-sm">
          <thead className="sr-only">
            <tr>
              <th>애플리케이션</th>
              <th>사용량</th>
              <th>비율</th>
              <th>상태</th>
            </tr>
          </thead>
          <tbody>
            {items.map((a) => {
              const other = a.app_name === "Others";
              return (
                <tr key={a.app_name} className="group">
                  <td className="w-[38%] max-w-0 py-1 pr-3">
                    <div className="truncate font-medium">{other ? "기타" : a.app_name}</div>
                    {a.category && (
                      <div className="truncate text-[11px] text-ink-3">{a.category}</div>
                    )}
                  </td>
                  <td className="py-1 pr-3">
                    {other ? (
                      <span className="text-xs text-ink-3">상위 10개 외 합계</span>
                    ) : (
                      <div
                        className="h-3 rounded-r-[4px] bg-series-1"
                        style={{ width: `${Math.max(1, (100 * a.total_bytes) / max)}%` }}
                        title={`${a.app_name}: ${fmtBytes(a.total_bytes)} (${fmtPct(a.share_pct)})`}
                      />
                    )}
                  </td>
                  <td className="w-24 py-1 pr-3 text-right tabular-nums">
                    <span className="font-semibold">{fmtBytes(a.total_bytes)}</span>
                    <span className="ml-1 text-xs text-ink-3">{fmtPct(a.share_pct, 0)}</span>
                  </td>
                  <td className="w-14 py-1 text-right">
                    {!other && <HealthLabel health={a.health} />}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
