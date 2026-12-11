/** TanStack Query hooks: the only way components read server state. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import type {
  Alert,
  AlertSummary,
  AppTop,
  ClientsCurrent,
  ClientsTrend,
  Device,
  DeviceDetail,
  DeviceDot,
  DownDevice,
  MonitoredTraffic,
  MonitoredTrend,
  PollerStatus,
  Port,
  Severity,
  Site,
  Summary,
  SwitchPortUsage,
  TrafficPoint,
  User,
} from "./types";

const S = 1000;
export const REFRESH = { fast: 30 * S, medium: 60 * S, slow: 5 * 60 * S } as const;

export type Range = "6h" | "24h" | "7d";
const RANGE_MS: Record<Range, number> = { "6h": 6 * 3600e3, "24h": 24 * 3600e3, "7d": 7 * 86400e3 };

function rangeQuery(range: Range) {
  // Rounded to the minute so the query key stays stable between renders.
  const to = Math.floor(Date.now() / 60000) * 60000;
  return { from: new Date(to - RANGE_MS[range]).toISOString(), to: new Date(to).toISOString() };
}

export function useSummary() {
  return useQuery({
    queryKey: ["summary"],
    queryFn: ({ signal }) => api.get<Summary>("/dashboard/summary", undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

export function useSites() {
  return useQuery({
    queryKey: ["sites"],
    queryFn: ({ signal }) => api.get<Site[]>("/sites", undefined, signal),
    staleTime: 10 * 60 * S,
  });
}

export function useStatusMap() {
  return useQuery({
    queryKey: ["status-map"],
    queryFn: ({ signal }) => api.get<DeviceDot[]>("/devices/status-map", undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

export function useDownDevices() {
  return useQuery({
    queryKey: ["devices-down"],
    queryFn: ({ signal }) => api.get<DownDevice[]>("/devices/down", undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

export interface DeviceFilter {
  device_class?: string;
  status?: string;
  site_id?: number;
  q?: string;
  page: number;
  page_size: number;
  sort?: string;
}

export function useDevices(filter: DeviceFilter) {
  return useQuery({
    queryKey: ["devices", filter],
    queryFn: ({ signal }) => api.get<Device[]>("/devices", { ...filter }, signal),
    refetchInterval: REFRESH.fast,
    placeholderData: keepPreviousData,
  });
}

export function useDevice(serial: string) {
  return useQuery({
    queryKey: ["device", serial],
    queryFn: ({ signal }) =>
      api.get<DeviceDetail>(`/devices/${encodeURIComponent(serial)}`, undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

export function useSwitchPorts(serial: string, enabled: boolean) {
  return useQuery({
    queryKey: ["ports", serial],
    queryFn: ({ signal }) =>
      api.get<Port[]>(`/switches/${encodeURIComponent(serial)}/ports`, undefined, signal),
    refetchInterval: REFRESH.medium,
    enabled,
  });
}

export function usePortTraffic(serial: string, port: string | null, range: Range) {
  return useQuery({
    queryKey: ["port-traffic", serial, port, range],
    queryFn: ({ signal }) =>
      api.get<{ bucket: string; series: TrafficPoint[] }>(
        `/switches/${encodeURIComponent(serial)}/ports/${port ?? ""}/traffic`,
        rangeQuery(range),
        signal,
      ),
    enabled: port !== null,
    refetchInterval: REFRESH.medium,
  });
}

export function useClientsCurrent() {
  return useQuery({
    queryKey: ["clients-current"],
    queryFn: ({ signal }) => api.get<ClientsCurrent>("/clients/current", undefined, signal),
    refetchInterval: REFRESH.medium,
  });
}

export function useClientsTrend(range: Range) {
  return useQuery({
    queryKey: ["clients-trend", range],
    queryFn: ({ signal }) => api.get<ClientsTrend>("/clients/trend", rangeQuery(range), signal),
    refetchInterval: REFRESH.medium,
    placeholderData: keepPreviousData,
  });
}

export function useMonitoredTraffic() {
  return useQuery({
    queryKey: ["traffic-monitored"],
    queryFn: ({ signal }) => api.get<MonitoredTraffic>("/traffic/monitored", undefined, signal),
    refetchInterval: REFRESH.medium,
  });
}

export function useMonitoredTrend(range: Range) {
  return useQuery({
    queryKey: ["traffic-trend", range],
    queryFn: ({ signal }) =>
      api.get<MonitoredTrend>("/traffic/monitored/trend", rangeQuery(range), signal),
    refetchInterval: REFRESH.medium,
    placeholderData: keepPreviousData,
  });
}

export function usePortUsage() {
  return useQuery({
    queryKey: ["port-usage"],
    queryFn: ({ signal }) => api.get<SwitchPortUsage[]>("/switches/port-usage", undefined, signal),
    refetchInterval: REFRESH.medium,
  });
}

export function useAppsTop(window: "1h" | "24h" | "7d", limit = 10) {
  return useQuery({
    queryKey: ["apps-top", window, limit],
    queryFn: ({ signal }) => api.get<AppTop>("/applications/top", { window, limit }, signal),
    refetchInterval: REFRESH.slow,
    placeholderData: keepPreviousData,
  });
}

export function useAlerts(params: {
  severity: Severity[];
  status: "active" | "cleared" | "all";
  limit?: number;
  cursor?: string | null;
}) {
  return useQuery({
    queryKey: ["alerts", params],
    queryFn: ({ signal }) =>
      api.get<Alert[]>(
        "/alerts",
        {
          severity: params.severity.join(","),
          status: params.status,
          limit: params.limit ?? 50,
          cursor: params.cursor ?? undefined,
        },
        signal,
      ),
    refetchInterval: REFRESH.fast,
    placeholderData: keepPreviousData,
  });
}

export function useAlertSummary() {
  return useQuery({
    queryKey: ["alerts-summary"],
    queryFn: ({ signal }) => api.get<AlertSummary>("/alerts/summary", undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

export function usePollerStatus() {
  return useQuery({
    queryKey: ["poller-status"],
    queryFn: ({ signal }) => api.get<PollerStatus>("/system/poller-status", undefined, signal),
    refetchInterval: REFRESH.fast,
  });
}

// ---- local dashboard administration (dashboard DB only, never HPE Central) ----

export function useUsers() {
  return useQuery({
    queryKey: ["users"],
    queryFn: ({ signal }) => api.get<User[]>("/users", undefined, signal),
  });
}

export function useUserMutations() {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries({ queryKey: ["users"] });
  return {
    create: useMutation({
      mutationFn: (body: { username: string; password: string; role: "admin" | "viewer" }) =>
        api.post("/users", body),
      onSuccess: done,
    }),
    update: useMutation({
      mutationFn: ({
        id,
        ...body
      }: {
        id: number;
        role?: string;
        is_active?: boolean;
        password?: string;
      }) => api.patch(`/users/${id}`, body),
      onSuccess: done,
    }),
    remove: useMutation({
      mutationFn: (id: number) => api.delete(`/users/${id}`),
      onSuccess: done,
    }),
  };
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) =>
      api.put("/auth/me/password", body),
  });
}
