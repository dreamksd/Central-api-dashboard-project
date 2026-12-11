import { type FormEvent, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/useAuth";

export function LoginPage() {
  const { state, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const from = (location.state as { from?: string } | null)?.from ?? "/";

  if (state.status === "authenticated") return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(username.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 423)
        setError("로그인 시도가 너무 많아 계정이 잠시 잠겼습니다. 10분 후 다시 시도하세요.");
      else if (err instanceof ApiError && err.status === 401)
        setError("아이디 또는 비밀번호가 맞지 않습니다.");
      else if (err instanceof ApiError && err.status === 429)
        setError("요청이 너무 많습니다. 잠시 후 다시 시도하세요.");
      else setError("서버에 연결할 수 없습니다. 네트워크 상태를 확인하세요.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form
        onSubmit={submit}
        className="w-full max-w-sm rounded-md border border-line bg-panel p-6"
        noValidate
      >
        <div className="mb-6 flex items-center gap-2">
          <img src="/favicon.svg" alt="" className="size-7" />
          <div>
            <h1 className="text-lg font-semibold tracking-tight">캠퍼스 네트워크 관제</h1>
            <p className="text-xs text-ink-3">관제 계정으로 로그인하세요</p>
          </div>
        </div>
        <label className="mb-3 block">
          <span className="mb-1 block text-sm text-ink-2">아이디</span>
          <input
            className="w-full rounded border border-line bg-bg px-3 py-2 text-sm outline-none focus:border-series-1"
            autoComplete="username"
            autoFocus
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
          />
        </label>
        <label className="mb-4 block">
          <span className="mb-1 block text-sm text-ink-2">비밀번호</span>
          <input
            type="password"
            className="w-full rounded border border-line bg-bg px-3 py-2 text-sm outline-none focus:border-series-1"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        {error && (
          <p className="mb-3 text-sm text-critical" role="alert">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy || !username || !password}
          className="w-full rounded bg-series-1 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          {busy ? "확인 중" : "로그인"}
        </button>
      </form>
    </div>
  );
}
