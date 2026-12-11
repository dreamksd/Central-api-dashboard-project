import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useDevices } from "../api/queries";
import { Panel } from "../components/Panel";
import { StatusLabel } from "../components/Status";
import { Empty, ErrorState, Loading } from "../components/States";
import { fmtAgo, fmtNum } from "../lib/format";
import { CLASS_LABEL, CLASS_ORDER } from "../lib/labels";

const PAGE_SIZE = 50;

export function DevicesPage() {
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const deviceClass = params.get("class") ?? "";
  const status = params.get("status") ?? "";
  const page = Number(params.get("page") ?? "1") || 1;

  const query = useDevices({
    device_class: deviceClass || undefined,
    status: status || undefined,
    q: params.get("q") || undefined,
    page,
    page_size: PAGE_SIZE,
  });
  const total = query.data?.meta.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next, { replace: true });
  };

  const select = "rounded border border-line bg-bg px-2 py-1.5 text-sm";
  return (
    <Panel
      title="장비"
      hint={`${fmtNum(total)}대`}
      asOf={query.data?.meta.data_as_of}
      bodyClassName="p-0"
    >
      <form
        className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2.5"
        onSubmit={(e) => {
          e.preventDefault();
          set("q", q.trim());
        }}
      >
        <input
          className={`${select} w-56`}
          placeholder="이름, IP, 시리얼 검색"
          aria-label="장비 검색"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select
          className={select}
          aria-label="장비 종류"
          value={deviceClass}
          onChange={(e) => set("class", e.target.value)}
        >
          <option value="">모든 종류</option>
          {CLASS_ORDER.map((c) => (
            <option key={c} value={c}>
              {CLASS_LABEL[c]}
            </option>
          ))}
        </select>
        <select
          className={select}
          aria-label="상태"
          value={status}
          onChange={(e) => set("status", e.target.value)}
        >
          <option value="">모든 상태</option>
          <option value="down">장애</option>
          <option value="up">정상</option>
          <option value="unknown">확인 불가</option>
        </select>
        <button
          type="submit"
          className="rounded border border-line px-3 py-1.5 text-sm hover:bg-panel-2"
        >
          검색
        </button>
      </form>
      {query.isPending ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} />
      ) : query.data.data.length === 0 ? (
        <Empty>조건에 맞는 장비가 없습니다</Empty>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-3">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">이름</th>
                <th className="px-3 py-2 font-medium">상태</th>
                <th className="px-3 py-2 font-medium">종류</th>
                <th className="px-3 py-2 font-medium">사이트</th>
                <th className="px-3 py-2 font-medium">건물/층</th>
                <th className="px-3 py-2 font-medium">모델</th>
                <th className="px-3 py-2 font-medium">IP</th>
                <th className="px-3 py-2 text-right font-medium">클라이언트</th>
                <th className="px-4 py-2 text-right font-medium">상태 변경</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {query.data.data.map((d) => (
                <tr key={d.serial} className="hover:bg-panel-2">
                  <td className="px-4 py-1.5 font-medium">
                    <Link
                      to={`/devices/${encodeURIComponent(d.serial)}`}
                      className="hover:underline"
                    >
                      {d.name}
                    </Link>
                  </td>
                  <td className="px-3 py-1.5">
                    <StatusLabel status={d.status} />
                  </td>
                  <td className="px-3 py-1.5 text-ink-2">{CLASS_LABEL[d.device_class]}</td>
                  <td className="px-3 py-1.5 text-ink-2">{d.site?.name ?? "–"}</td>
                  <td className="px-3 py-1.5 text-ink-2">
                    {[d.building, d.floor && `${d.floor}층`].filter(Boolean).join(" ") || "–"}
                  </td>
                  <td className="px-3 py-1.5 text-ink-2">{d.model ?? "–"}</td>
                  <td className="px-3 py-1.5 tabular-nums text-ink-2">{d.ip_address ?? "–"}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{fmtNum(d.client_count)}</td>
                  <td className="px-4 py-1.5 text-right text-xs text-ink-3">
                    {fmtAgo(d.status_changed_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center justify-end gap-2 border-t border-line px-4 py-2 text-sm">
        <button
          type="button"
          className="rounded border border-line px-2.5 py-1 disabled:opacity-40"
          disabled={page <= 1}
          onClick={() => set("page", String(page - 1))}
        >
          이전
        </button>
        <span className="text-ink-2 tabular-nums">
          {page} / {pages}
        </span>
        <button
          type="button"
          className="rounded border border-line px-2.5 py-1 disabled:opacity-40"
          disabled={page >= pages}
          onClick={() => set("page", String(page + 1))}
        >
          다음
        </button>
      </div>
    </Panel>
  );
}
