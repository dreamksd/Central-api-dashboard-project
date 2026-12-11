export const SERIES = { a: "var(--series-1)", b: "var(--series-2)" } as const;

export function timeTick(rangeMs: number) {
  return (v: number) =>
    new Date(v).toLocaleString("ko-KR", {
      timeZone: "Asia/Seoul",
      hour12: false,
      ...(rangeMs > 2 * 86400e3
        ? { month: "numeric", day: "numeric" }
        : { hour: "2-digit", minute: "2-digit" }),
    });
}

/** Round an axis maximum up to 1/2/2.5/5 x 10^n so ticks land on readable values. */
export function niceMax(v: number): number {
  if (!(v > 0)) return 1;
  const mag = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((m) => m * mag >= v) ?? 10;
  return step * mag;
}
