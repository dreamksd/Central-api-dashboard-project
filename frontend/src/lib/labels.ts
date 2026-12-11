import type { DeviceClass, Severity } from "../api/types";

export const CLASS_LABEL: Record<DeviceClass, string> = {
  "switch-core": "코어",
  "switch-aggregation": "AGG",
  "switch-access": "ACC",
  ap: "AP",
  "gateway-ubt": "UBT GW",
  "gateway-wireless": "WLC GW",
  "gateway-unknown": "GW (미분류)",
};

export const CLASS_ORDER: DeviceClass[] = [
  "switch-core",
  "switch-aggregation",
  "switch-access",
  "ap",
  "gateway-ubt",
  "gateway-wireless",
  "gateway-unknown",
];

export const SEVERITY_LABEL: Record<Severity, string> = {
  critical: "Critical",
  major: "Major",
  minor: "Minor",
  warning: "Warning",
  info: "Info",
};

export const SEVERITIES: Severity[] = ["critical", "major", "minor", "warning", "info"];

export const STATUS_LABEL: Record<string, string> = {
  up: "정상",
  down: "장애",
  unknown: "확인 불가",
};
