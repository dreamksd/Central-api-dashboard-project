import { CircleCheck } from "lucide-react";
import { Link } from "react-router";
import { useDownDevices } from "../../api/queries";
import { Panel } from "../../components/Panel";
import { ErrorState, Loading } from "../../components/States";
import { fmtDuration } from "../../lib/format";
import { CLASS_LABEL } from "../../lib/labels";

export function DownList() {
  const q = useDownDevices();
  const items = q.data?.data ?? [];
  return (
    <Panel
      title="장애 장비"
      hint="영향 큰 순서"
      asOf={q.data?.meta.data_as_of}
      bodyClassName="p-0"
      className="max-h-[460px]"
    >
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : items.length === 0 ? (
        <div className="flex h-32 items-center justify-center gap-2 text-sm text-good">
          <CircleCheck size={16} aria-hidden /> 다운된 장비가 없습니다
        </div>
      ) : (
        <ul className="max-h-[400px] divide-y divide-line overflow-y-auto">
          {items.map((d) => (
            <li key={d.serial}>
              <Link
                to={`/devices/${encodeURIComponent(d.serial)}`}
                className="grid grid-cols-[1fr_auto] gap-x-3 px-4 py-2 hover:bg-panel-2"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span className="size-2 shrink-0 rounded-[2px] bg-critical" aria-hidden />
                  <span className="truncate text-sm font-semibold">{d.name}</span>
                </span>
                <span className="text-right text-sm font-medium text-critical tabular-nums">
                  {fmtDuration(d.down_duration_s)}
                </span>
                <span className="truncate pl-4 text-xs text-ink-3">
                  {CLASS_LABEL[d.device_class]}
                  {d.site ? `, ${d.site.name}` : ""}
                  {d.building ? ` ${d.building}` : ""}
                </span>
                <span className="text-right text-xs text-ink-3">
                  {d.active_alerts_count > 0 ? `알람 ${d.active_alerts_count}` : ""}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
