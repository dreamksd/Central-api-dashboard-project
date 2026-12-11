import { type FormEvent, useState } from "react";
import { ApiError } from "../api/client";
import { useChangePassword } from "../api/queries";
import { useAuth } from "../auth/useAuth";
import { Panel } from "../components/Panel";

const input = "w-full rounded border border-line bg-bg px-3 py-2 text-sm";

export function AccountPage() {
  const { state, logout } = useAuth();
  const m = useChangePassword();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const mismatch = confirm.length > 0 && next !== confirm;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mismatch) return;
    // Changing the password revokes every session, so sign in again afterwards.
    m.mutate({ current_password: current, new_password: next }, { onSuccess: () => void logout() });
  };

  return (
    <Panel title="계정 설정" hint={state.user?.username} className="max-w-md">
      <form onSubmit={submit} className="grid gap-3">
        <label className="grid gap-1 text-sm text-ink-2">
          현재 비밀번호
          <input
            className={input}
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            required
          />
        </label>
        <label className="grid gap-1 text-sm text-ink-2">
          새 비밀번호 (12자 이상)
          <input
            className={input}
            type="password"
            autoComplete="new-password"
            minLength={12}
            value={next}
            onChange={(e) => setNext(e.target.value)}
            required
          />
        </label>
        <label className="grid gap-1 text-sm text-ink-2">
          새 비밀번호 확인
          <input
            className={input}
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
          />
        </label>
        {mismatch && <p className="text-sm text-critical">새 비밀번호가 서로 다릅니다.</p>}
        {m.isError && (
          <p className="text-sm text-critical" role="alert">
            {m.error instanceof ApiError && m.error.status === 400
              ? "현재 비밀번호가 맞지 않습니다."
              : "비밀번호를 바꾸지 못했습니다."}
          </p>
        )}
        <p className="text-xs text-ink-3">비밀번호를 바꾸면 모든 기기에서 로그아웃됩니다.</p>
        <button
          type="submit"
          disabled={m.isPending || mismatch || next.length < 12}
          className="rounded bg-series-1 py-2 text-sm font-semibold text-white disabled:opacity-50"
        >
          비밀번호 변경
        </button>
      </form>
    </Panel>
  );
}
