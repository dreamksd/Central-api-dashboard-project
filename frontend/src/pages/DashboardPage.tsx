import { AlertFeed } from "../features/dashboard/AlertFeed";
import { AppsPanel } from "../features/dashboard/AppsPanel";
import { ClientsPanel } from "../features/dashboard/ClientsPanel";
import { DeviceMatrix } from "../features/dashboard/DeviceMatrix";
import { DownList } from "../features/dashboard/DownList";
import { PortUsagePanel } from "../features/dashboard/PortUsagePanel";
import { TrafficPanel } from "../features/dashboard/TrafficPanel";

/*
 *  ┌──────────── device matrix ────────────┬ down list ┬─ alerts ─┐
 *  ├──── clients trend ────┬── core traffic (2x2) ─────┤  feed    │
 *  ├──── port usage ───────┴── applications ───────────┤          │
 *  └───────────────────────────────────────────────────┴──────────┘
 */
export function DashboardPage() {
  return (
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_340px] 2xl:grid-cols-[minmax(0,1fr)_380px]">
      <div className="grid min-w-0 gap-3">
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_320px]">
          <DeviceMatrix />
          <DownList />
        </div>
        <div className="grid gap-3 lg:grid-cols-2">
          <ClientsPanel />
          <TrafficPanel />
        </div>
        <div className="grid gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          <PortUsagePanel />
          <AppsPanel />
        </div>
      </div>
      <div className="min-h-[480px] xl:sticky xl:top-16 xl:h-[calc(100vh-5rem)]">
        <AlertFeed />
      </div>
    </div>
  );
}
