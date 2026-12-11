const TZ = "Asia/Seoul";
const nf = new Intl.NumberFormat("ko-KR");

export function fmtNum(n: number | null | undefined): string {
  return n == null ? "–" : nf.format(Math.round(n));
}

export function fmtPct(n: number | null | undefined, digits = 1): string {
  return n == null ? "–" : `${n.toFixed(digits)}%`;
}

function scale(value: number, units: string[], base: number): string {
  let v = value;
  let i = 0;
  while (Math.abs(v) >= base && i < units.length - 1) {
    v /= base;
    i += 1;
  }
  const digits = v >= 100 || i === 0 ? 0 : 1;
  return `${v.toFixed(digits)} ${units[i]}`;
}

export function fmtBps(bps: number | null | undefined): string {
  return bps == null ? "–" : scale(bps, ["bps", "Kbps", "Mbps", "Gbps", "Tbps"], 1000);
}

export function fmtBytes(bytes: number | null | undefined): string {
  return bytes == null ? "–" : scale(bytes, ["B", "KB", "MB", "GB", "TB", "PB"], 1024);
}

export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "–";
  const s = Math.max(0, Math.floor(seconds));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return h ? `${d}일 ${h}시간` : `${d}일`;
  if (h > 0) return m ? `${h}시간 ${m}분` : `${h}시간`;
  if (m > 0) return `${m}분`;
  return `${s}초`;
}

export function fmtTime(iso: string | number | null | undefined): string {
  if (iso == null) return "–";
  return new Date(iso).toLocaleTimeString("ko-KR", {
    timeZone: TZ,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("ko-KR", {
    timeZone: TZ,
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function fmtAgo(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "기록 없음";
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}초 전`;
  if (s < 3600) return `${Math.floor(s / 60)}분 전`;
  if (s < 86400) return `${Math.floor(s / 3600)}시간 전`;
  return `${Math.floor(s / 86400)}일 전`;
}

export function secondsSince(iso: string | null | undefined): number | null {
  return iso ? (Date.now() - new Date(iso).getTime()) / 1000 : null;
}
