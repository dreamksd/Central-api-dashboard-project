import {
  AlertOctagon,
  AlertTriangle,
  CircleCheck,
  CircleHelp,
  CircleX,
  Info,
  TriangleAlert,
} from "lucide-react";
import type { DeviceStatus, Severity } from "../api/types";
import { SEVERITY_LABEL, STATUS_LABEL } from "../lib/labels";
import { SEVERITY_COLOR } from "../lib/severity";

/* Status colors are always paired with an icon and a text label (never color alone). */

const STATUS_STYLE: Record<DeviceStatus, { cls: string; Icon: typeof CircleCheck }> = {
  up: { cls: "text-good", Icon: CircleCheck },
  down: { cls: "text-critical", Icon: CircleX },
  unknown: { cls: "text-ink-3", Icon: CircleHelp },
};

export function StatusLabel({ status }: { status: DeviceStatus }) {
  const s = STATUS_STYLE[status] ?? STATUS_STYLE.unknown;
  return (
    <span className={`inline-flex items-center gap-1 text-sm font-medium ${s.cls}`}>
      <s.Icon size={14} aria-hidden />
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

const SEVERITY_STYLE: Record<Severity, { cls: string; Icon: typeof Info }> = {
  critical: { cls: SEVERITY_COLOR.critical, Icon: AlertOctagon },
  major: { cls: SEVERITY_COLOR.major, Icon: AlertTriangle },
  minor: { cls: SEVERITY_COLOR.minor, Icon: TriangleAlert },
  warning: { cls: SEVERITY_COLOR.warning, Icon: TriangleAlert },
  info: { cls: SEVERITY_COLOR.info, Icon: Info },
};

export function SeverityLabel({
  severity,
  compact = false,
}: {
  severity: Severity;
  compact?: boolean;
}) {
  const s = SEVERITY_STYLE[severity] ?? SEVERITY_STYLE.info;
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 text-xs font-semibold ${s.cls}`}>
      <s.Icon size={compact ? 13 : 14} aria-hidden />
      {SEVERITY_LABEL[severity] ?? severity}
    </span>
  );
}

const HEALTH: Record<string, { cls: string; label: string; Icon: typeof Info }> = {
  good: { cls: "text-good", label: "양호", Icon: CircleCheck },
  fair: { cls: "text-warning", label: "보통", Icon: TriangleAlert },
  poor: { cls: "text-critical", label: "나쁨", Icon: CircleX },
};

export function HealthLabel({ health }: { health: string | null }) {
  const h = health ? HEALTH[health] : undefined;
  if (!h) return <span className="text-xs text-ink-3">–</span>;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-medium ${h.cls}`}>
      <h.Icon size={13} aria-hidden />
      {h.label}
    </span>
  );
}
