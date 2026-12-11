import { type FormEvent, useState } from "react";
import { ApiError } from "../api/client";
import { useUserMutations, useUsers } from "../api/queries";
import type { User } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Panel } from "../components/Panel";
import { ErrorState, Loading } from "../components/States";
import { fmtDateTime } from "../lib/format";

const input = "rounded border border-line bg-bg px-2 py-1.5 text-sm";

function errText(e: unknown): string {
  return e instanceof ApiError ? e.message : "요청에 실패했습니다";
}

function CreateUser() {
  const { create } = useUserMutations();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"viewer" | "admin">("viewer");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(
      { username: username.trim(), password, role },
      {
        onSuccess: () => {
          setUsername("");
          setPassword("");
        },
      },
    );
  };
  return (
    <form
      onSubmit={submit}
      className="flex flex-wrap items-end gap-2 border-b border-line px-4 py-3"
    >
      <label className="grid gap-1 text-xs text-ink-2">
        아이디
        <input
          className={input}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="off"
          required
          minLength={3}
        />
      </label>
      <label className="grid gap-1 text-xs text-ink-2">
        초기 비밀번호 (12자 이상)
        <input
          className={input}
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="new-password"
          required
          minLength={12}
        />
      </label>
      <label className="grid gap-1 text-xs text-ink-2">
        권한
        <select
          className={input}
          value={role}
          onChange={(e) => setRole(e.target.value as "viewer" | "admin")}
        >
          <option value="viewer">조회</option>
          <option value="admin">관리자</option>
        </select>
      </label>
      <button
        type="submit"
        disabled={create.isPending}
        className="rounded bg-series-1 px-3 py-1.5 text-sm font-semibold text-white disabled:opacity-50"
      >
        사용자 추가
      </button>
      {create.isError && <span className="text-sm text-critical">{errText(create.error)}</span>}
      {create.isSuccess && <span className="text-sm text-good">사용자를 추가했습니다</span>}
    </form>
  );
}

function Row({ u, self }: { u: User; self: boolean }) {
  const { update, remove } = useUserMutations();
  const [err, setErr] = useState<string | null>(null);
  const onError = (e: unknown) => setErr(errText(e));
  return (
    <tr className="hover:bg-panel-2">
      <td className="px-4 py-2 font-medium">
        {u.username}
        {self && <span className="ml-2 text-xs text-ink-3">(나)</span>}
      </td>
      <td className="px-3 py-2">
        <select
          className={input}
          aria-label={`${u.username} 권한`}
          value={u.role}
          disabled={self}
          onChange={(e) => update.mutate({ id: u.id, role: e.target.value }, { onError })}
        >
          <option value="viewer">조회</option>
          <option value="admin">관리자</option>
        </select>
      </td>
      <td className={`px-3 py-2 ${u.is_active ? "text-good" : "text-ink-3"}`}>
        {u.is_active ? "사용" : "중지"}
      </td>
      <td className="px-3 py-2 text-xs text-ink-3">{fmtDateTime(u.last_login_at)}</td>
      <td className="px-4 py-2 text-right">
        {!self && (
          <div className="flex justify-end gap-2">
            <button
              type="button"
              className="rounded border border-line px-2 py-1 text-xs hover:bg-panel"
              onClick={() => update.mutate({ id: u.id, is_active: !u.is_active }, { onError })}
            >
              {u.is_active ? "사용 중지" : "다시 사용"}
            </button>
            <button
              type="button"
              className="rounded border border-line px-2 py-1 text-xs text-critical hover:bg-panel"
              onClick={() => {
                if (window.confirm(`${u.username} 계정을 삭제할까요? 되돌릴 수 없습니다.`))
                  remove.mutate(u.id, { onError });
              }}
            >
              삭제
            </button>
          </div>
        )}
        {err && <div className="mt-1 text-xs text-critical">{err}</div>}
      </td>
    </tr>
  );
}

export function UsersPage() {
  const q = useUsers();
  const { state } = useAuth();
  return (
    <Panel
      title="대시보드 사용자"
      hint="이 대시보드의 로컬 계정입니다. HPE Central 계정과 무관합니다."
      bodyClassName="p-0"
    >
      <CreateUser />
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-ink-3">
            <tr className="border-b border-line">
              <th className="px-4 py-2 font-medium">아이디</th>
              <th className="px-3 py-2 font-medium">권한</th>
              <th className="px-3 py-2 font-medium">상태</th>
              <th className="px-3 py-2 font-medium">마지막 로그인</th>
              <th className="px-4 py-2" />
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {q.data.data.map((u) => (
              <Row key={u.id} u={u} self={u.id === state.user?.id} />
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
