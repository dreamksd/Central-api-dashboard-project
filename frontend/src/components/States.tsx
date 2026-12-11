import { ApiError } from "../api/client";

export function Loading({
  label = "불러오는 중",
  className = "h-32",
}: {
  label?: string;
  className?: string;
}) {
  return (
    <div
      className={`flex items-center justify-center text-sm text-ink-3 ${className}`}
      role="status"
    >
      <span className="mr-2 inline-block size-3 animate-pulse rounded-full bg-ink-3" aria-hidden />
      {label}
    </div>
  );
}

export function ErrorState({ error, className = "h-32" }: { error: unknown; className?: string }) {
  const msg =
    error instanceof ApiError
      ? error.status >= 500
        ? "대시보드 서버에 연결할 수 없습니다. 잠시 후 자동으로 다시 시도합니다."
        : error.message
      : "데이터를 불러오지 못했습니다. 네트워크 연결을 확인하세요.";
  return (
    <div
      className={`flex items-center justify-center px-4 text-center text-sm text-critical ${className}`}
      role="alert"
    >
      {msg}
    </div>
  );
}

export function Empty({
  children,
  className = "h-32",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`flex items-center justify-center text-sm text-ink-3 ${className}`}>
      {children}
    </div>
  );
}
