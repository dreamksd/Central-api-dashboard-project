// Mirrors backend/app/schemas (docs/API_SPEC.md).

export type DeviceClass =
  | "switch-core"
  | "switch-aggregation"
  | "switch-access"
  | "ap"
  | "gateway-ubt"
  | "gateway-wireless"
  | "gateway-unknown";
export type DeviceStatus = "up" | "down" | "unknown";
export type Severity = "critical" | "major" | "minor" | "warning" | "info";
export type Role = "admin" | "viewer";

export interface Meta {
  total?: number | null;
  page?: number | null;
  page_size?: number | null;
  data_as_of?: string | null;
  next_cursor?: string | null;
  summary?: PortTotalsSummary;
}

export interface Envelope<T> {
  data: T;
  meta: Meta;
}

export interface SiteRef {
  id: number;
  name: string;
}

export interface UpDown {
  up: number;
  down: number;
  unknown: number;
}

export interface User {
  id: number;
  username: string;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
}

export interface TokenOut {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface Site {
  id: number;
  name: string;
  address: string | null;
  health: string | null;
  device_counts: { switch: number; ap: number; gateway: number };
}

export interface Summary {
  devices: {
    total: number;
    up: number;
    down: number;
    unknown: number;
    by_class: Record<string, UpDown>;
  };
  clients: { wired: number; wireless: number; total: number };
  alerts_active: Record<Severity, number>;
  ports: { total: number; active: number; utilization_pct: number };
}

export interface DeviceDot {
  serial: string;
  name: string;
  device_class: DeviceClass;
  site_id: number | null;
  building: string | null;
  status: DeviceStatus;
}

export interface Device {
  serial: string;
  name: string;
  device_type: "switch" | "ap" | "gateway";
  device_class: DeviceClass;
  model: string | null;
  ip_address: string | null;
  firmware: string | null;
  site: SiteRef | null;
  building: string | null;
  floor: string | null;
  status: DeviceStatus;
  status_changed_at: string | null;
  last_seen_at: string | null;
  uptime_s: number | null;
  client_count: number | null;
  role_source: "auto" | "manual";
}

export interface DownDevice extends Device {
  down_duration_s: number | null;
  active_alerts_count: number;
}

export interface Alert {
  id: number;
  severity: Severity;
  status: "active" | "cleared";
  category: string | null;
  alert_type: string | null;
  summary: string | null;
  device: { serial: string; name: string; device_class: DeviceClass } | null;
  site: SiteRef | null;
  raised_at: string;
  cleared_at: string | null;
}

export interface DeviceDetail extends Device {
  recent_events: { old_status: string | null; new_status: string; occurred_at: string }[];
  active_alerts: Alert[];
  port_summary: { total: number; active: number; uplinks: number } | null;
}

export interface Port {
  port_name: string;
  port_index: number | null;
  admin_status: string | null;
  oper_status: string | null;
  speed_mbps: number | null;
  is_uplink: boolean;
  description: string | null;
  vlan_mode: string | null;
  neighbour: string | null;
  in_bps: number | null;
  out_bps: number | null;
  traffic_updated_at: string | null;
}

export interface ClientsCurrent {
  wired: number;
  wireless: number;
  total: number;
  by_site: { site_id: number; name: string; wired: number; wireless: number }[];
}

export interface ClientsTrend {
  bucket: string;
  series: { ts: string; wired: number | null; wireless: number | null }[];
}

export interface SwitchPortUsage {
  serial: string;
  name: string;
  switch_role: string | null;
  site_id: number | null;
  building: string | null;
  status: DeviceStatus;
  total_ports: number;
  active_ports: number;
  utilization_pct: number;
}

export interface PortTotalsSummary {
  total_ports: number;
  active_ports: number;
  utilization_pct: number;
}

export interface MonitoredPort {
  label: string;
  group: "wired" | "wireless";
  device_name: string;
  serial: string | null;
  port_name: string;
  status: string | null;
  speed_mbps: number | null;
  in_bps: number | null;
  out_bps: number | null;
  utilization_pct: number | null;
  updated_at: string | null;
}

export interface MonitoredTraffic {
  ports: MonitoredPort[];
  totals: Record<"wired" | "wireless", { in_bps: number; out_bps: number }>;
}

export interface TrafficPoint {
  ts: string;
  in_bps: number | null;
  out_bps: number | null;
}

export interface MonitoredTrend {
  bucket: string;
  series: { label: string; group: "wired" | "wireless"; points: TrafficPoint[] }[];
}

export interface AppItem {
  app_name: string;
  category: string | null;
  health: "good" | "fair" | "poor" | null;
  tx_bytes: number;
  rx_bytes: number;
  total_bytes: number;
  share_pct: number;
}

export interface AppTop {
  window: string;
  items: AppItem[];
  total_bytes: number;
}

export interface SiteStatus {
  site: SiteRef;
  group: string | null;
  by_class: Record<string, UpDown>;
  down_count: number;
  health: "ok" | "degraded" | "critical";
}

export interface AlertSummary {
  active: Record<Severity, number>;
  last_24h_raised: number;
}

export interface JobStatus {
  job_name: string;
  interval_s: number | null;
  last_status: "running" | "success" | "partial" | "failed" | "skipped" | null;
  last_started_at: string | null;
  last_finished_at: string | null;
  last_success_at: string | null;
  last_duration_ms: number | null;
  api_calls: number | null;
  rate_limited_count: number | null;
  last_error: string | null;
  next_run_at: string | null;
  stale: boolean;
}

export interface PollerStatus {
  mode: "mock" | "live";
  jobs: JobStatus[];
  api_usage: {
    calls_last_hour: number;
    rate_limited_last_hour: number;
    quota_limit: number | null;
    quota_remaining: number | null;
  };
}
