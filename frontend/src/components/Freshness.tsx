import { useEffect, useState } from "react";
import { fmtAgo, fmtDateTime } from "../lib/format";

/** "n분 전" badge for the last successful poll; turns amber when the data is older than expected. */
export function Freshness({
  asOf,
  staleAfterS = 600,
}: {
  asOf: string | null | undefined;
  staleAfterS?: number;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(t);
  }, []);
  const age = asOf ? (now - new Date(asOf).getTime()) / 1000 : null;
  const stale = age === null || age > staleAfterS;
  return (
    <span
      className={`text-xs ${stale ? "font-medium text-warning" : "text-ink-3"}`}
      title={asOf ? `마지막 수집 ${fmtDateTime(asOf)}` : "아직 수집된 데이터가 없습니다"}
    >
      {stale && asOf ? "지연 " : ""}
      {fmtAgo(asOf, now)}
    </span>
  );
}
