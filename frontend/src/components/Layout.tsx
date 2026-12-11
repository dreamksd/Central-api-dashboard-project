import { LogOut, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet } from "react-router";
import { useAlertSummary, useSummary } from "../api/queries";
import { useAuth } from "../auth/useAuth";
import { useTheme } from "../lib/theme";
import { fmtNum } from "../lib/format";

const NAV = [
  { to: "/", label: "대시보드", end: true },
  { to: "/devices", label: "장비" },
  { to: "/alerts", label: "알람" },
  { to: "/system", label: "수집 상태" },
];

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <span className="hidden text-sm tabular-nums text-ink-2 lg:inline">
      {now.toLocaleString("ko-KR", {
        timeZone: "Asia/Seoul",
        month: "long",
        day: "numeric",
        weekday: "short",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      })}
    </span>
  );
}

/** Network-wide state in one line: what an operator reads first from across the room. */
function NetworkState() {
  const { data } = useSummary();
  const alerts = useAlertSummary().data?.data.active;
  if (!data) return null;
  const d = data.data.devices;
  const critical = alerts?.critical ?? 0;
  const ok = d.down === 0 && critical === 0;
  return (
    <div
      className={`flex items-center gap-2 rounded px-2.5 py-1 text-sm font-semibold whitespace-nowrap ${
        ok ? "bg-good/12 text-good" : "bg-critical/15 text-critical"
      }`}
      role="status"
      aria-live="polite"
    >
      <span
        className={`size-2 rounded-full ${ok ? "bg-good" : "bg-critical led-down"}`}
        aria-hidden
      />
      {ok
        ? "전체 정상"
        : `장애 장비 ${fmtNum(d.down)}대${critical ? `, Critical 알람 ${critical}건` : ""}`}
    </div>
  );
}

export function Layout() {
  const { state, logout } = useAuth();
  const [theme, toggleTheme] = useTheme();
  const user = state.user;
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 flex min-h-12 flex-wrap items-center gap-x-4 gap-y-1 border-b border-line bg-panel px-3 py-1.5 sm:px-4">
        <span className="flex items-center gap-2 font-semibold tracking-tight whitespace-nowrap">
          <img src="/favicon.svg" alt="" className="size-5" />
          <span className="hidden sm:inline">캠퍼스 네트워크 관제</span>
        </span>
        <nav
          className="order-last -mx-1 flex w-full items-center gap-1 overflow-x-auto md:order-none md:mx-0 md:w-auto"
          aria-label="주 메뉴"
        >
          {[...NAV, ...(user?.role === "admin" ? [{ to: "/users", label: "사용자" }] : [])].map(
            (n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={"end" in n ? n.end : false}
                className={({ isActive }) =>
                  `rounded px-2.5 py-1 text-sm whitespace-nowrap ${isActive ? "bg-panel-2 font-semibold text-ink" : "text-ink-2 hover:text-ink"}`
                }
              >
                {n.label}
              </NavLink>
            ),
          )}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <NetworkState />
          <Clock />
          <button
            type="button"
            onClick={toggleTheme}
            className="rounded p-1.5 text-ink-2 hover:bg-panel-2 hover:text-ink"
            aria-label={theme === "dark" ? "라이트 모드로 전환" : "다크 모드로 전환"}
            title={theme === "dark" ? "라이트 모드" : "다크 모드"}
          >
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          {user && (
            <NavLink
              to="/account"
              className="hidden text-sm text-ink-2 hover:text-ink md:inline"
              title="계정 설정"
            >
              {user.username}
            </NavLink>
          )}
          <button
            type="button"
            onClick={() => void logout()}
            className="rounded p-1.5 text-ink-2 hover:bg-panel-2 hover:text-ink"
            aria-label="로그아웃"
            title="로그아웃"
          >
            <LogOut size={16} />
          </button>
        </div>
      </header>
      <main className="flex-1 p-3 lg:p-4">
        <Outlet />
      </main>
    </div>
  );
}
