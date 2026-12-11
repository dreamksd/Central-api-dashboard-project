import { useMemo } from "react";
import { Link } from "react-router";
import { useSites, useStatusMap } from "../../api/queries";
import type { DeviceClass, DeviceDot } from "../../api/types";
import { Panel } from "../../components/Panel";
import { ErrorState, Loading } from "../../components/States";
import { fmtNum } from "../../lib/format";
import { STATUS_LABEL } from "../../lib/labels";

/*
 * The LED matrix: every device in the network is one lamp, laid out like a rack-room status
 * board. Healthy lamps are deliberately dim so a failed one (red, breathing) is found at a glance.
 */

const ROWS: { label: string; classes: DeviceClass[] }[] = [
  { label: "코어/AGG", classes: ["switch-core", "switch-aggregation"] },
  { label: "ACC", classes: ["switch-access"] },
  { label: "AP", classes: ["ap"] },
  { label: "게이트웨이", classes: ["gateway-ubt", "gateway-wireless", "gateway-unknown"] },
];

function Lamp({ d }: { d: DeviceDot }) {
  const title = `${d.name} (${STATUS_LABEL[d.status] ?? d.status})`;
  if (d.status === "down") {
    return (
      <Link
        to={`/devices/${encodeURIComponent(d.serial)}`}
        title={title}
        aria-label={`장애: ${d.name}`}
        className="led-down block size-[9px] rounded-[2px] bg-critical"
      />
    );
  }
  return (
    <span
      title={title}
      className={`block size-[9px] rounded-[2px] ${d.status === "up" ? "bg-dot-up" : "bg-dot-unknown"}`}
    />
  );
}

interface SiteBlock {
  id: number | null;
  name: string;
  rows: { label: string; dots: DeviceDot[]; down: number }[];
  total: number;
  down: number;
}

export function DeviceMatrix() {
  const map = useStatusMap();
  const sites = useSites();

  const blocks = useMemo<SiteBlock[]>(() => {
    const dots = map.data?.data ?? [];
    const names = new Map((sites.data?.data ?? []).map((s) => [s.id, s.name]));
    const bySite = new Map<number | null, DeviceDot[]>();
    for (const d of dots) {
      const list = bySite.get(d.site_id) ?? [];
      list.push(d);
      bySite.set(d.site_id, list);
    }
    return [...bySite.entries()].map(([id, list]) => {
      const rows = ROWS.map((r) => {
        const rowDots = list.filter((d) => r.classes.includes(d.device_class));
        return {
          label: r.label,
          dots: rowDots,
          down: rowDots.filter((d) => d.status === "down").length,
        };
      }).filter((r) => r.dots.length > 0);
      return {
        id,
        name: id === null ? "사이트 미지정" : (names.get(id) ?? `사이트 ${id}`),
        rows,
        total: list.length,
        down: list.filter((d) => d.status === "down").length,
      };
    });
  }, [map.data, sites.data]);

  const totals = useMemo(() => {
    const dots = map.data?.data ?? [];
    return {
      up: dots.filter((d) => d.status === "up").length,
      down: dots.filter((d) => d.status === "down").length,
      unknown: dots.filter((d) => d.status === "unknown").length,
    };
  }, [map.data]);

  return (
    <Panel
      title="장비 상태"
      hint={map.data ? `전체 ${fmtNum(map.data.data.length)}대` : undefined}
      asOf={map.data?.meta.data_as_of}
      staleAfterS={600}
      actions={
        <div className="hidden items-center gap-3 text-xs text-ink-2 sm:flex">
          <span className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-[2px] bg-dot-up" aria-hidden />
            정상 {fmtNum(totals.up)}
          </span>
          <span className="inline-flex items-center gap-1.5 font-semibold text-critical">
            <span className="size-2 rounded-[2px] bg-critical" aria-hidden />
            장애 {fmtNum(totals.down)}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-[2px] bg-dot-unknown" aria-hidden />
            확인 불가 {fmtNum(totals.unknown)}
          </span>
        </div>
      }
    >
      {map.isPending ? (
        <Loading />
      ) : map.isError ? (
        <ErrorState error={map.error} />
      ) : (
        <div className="grid gap-x-6 gap-y-5 [grid-template-columns:repeat(auto-fill,minmax(250px,1fr))]">
          {blocks.map((b) => (
            <div key={b.id ?? "none"} className="min-w-0">
              <div className="mb-2 flex items-baseline gap-2 border-b border-line pb-1">
                <h3 className="truncate text-sm font-semibold">{b.name}</h3>
                <span className="text-xs text-ink-3">{fmtNum(b.total)}대</span>
                {b.down > 0 && (
                  <span className="ml-auto text-xs font-semibold text-critical">장애 {b.down}</span>
                )}
              </div>
              <div className="space-y-1.5">
                {b.rows.map((r) => (
                  <div key={r.label} className="grid grid-cols-[4.5rem_1fr] items-start gap-2">
                    <span
                      className={`pt-px text-[11px] leading-[11px] ${r.down ? "font-semibold text-critical" : "text-ink-3"}`}
                    >
                      {r.label}
                    </span>
                    <div
                      className="flex flex-wrap gap-[3px]"
                      aria-label={`${b.name} ${r.label} ${r.dots.length}대, 장애 ${r.down}대`}
                    >
                      {r.dots.map((d) => (
                        <Lamp key={d.serial} d={d} />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}
