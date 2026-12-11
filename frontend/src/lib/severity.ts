import type { Severity } from "../api/types";

/** Severity -> status token. critical/major/minor map to the reserved status colors. */
export const SEVERITY_COLOR: Record<Severity, string> = {
  critical: "text-critical",
  major: "text-serious",
  minor: "text-warning",
  warning: "text-ink-2",
  info: "text-ink-3",
};
