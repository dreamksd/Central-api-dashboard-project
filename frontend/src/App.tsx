import type { ReactNode } from "react";
import {
  createBrowserRouter,
  Link,
  Navigate,
  Outlet,
  RouterProvider,
  useLocation,
} from "react-router";
import { useAuth } from "./auth/useAuth";
import { Layout } from "./components/Layout";
import { Loading } from "./components/States";
import { AccountPage } from "./pages/AccountPage";
import { AlertsPage } from "./pages/AlertsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DeviceDetailPage } from "./pages/DeviceDetailPage";
import { DevicesPage } from "./pages/DevicesPage";
import { LoginPage } from "./pages/LoginPage";
import { SystemPage } from "./pages/SystemPage";
import { UsersPage } from "./pages/UsersPage";

function RequireAuth() {
  const { state } = useAuth();
  const location = useLocation();
  if (state.status === "loading") return <Loading className="h-screen" label="세션 확인 중" />;
  if (state.status === "anonymous")
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return <Outlet />;
}

function RequireAdmin({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  return state.user?.role === "admin" ? children : <Navigate to="/" replace />;
}

function NotFound() {
  return (
    <div className="flex h-64 flex-col items-center justify-center gap-2 text-sm text-ink-2">
      <p>요청한 페이지가 없습니다.</p>
      <Link to="/" className="text-series-1 hover:underline">
        대시보드로 이동
      </Link>
    </div>
  );
}

const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <Layout />,
        children: [
          { index: true, element: <DashboardPage /> },
          { path: "devices", element: <DevicesPage /> },
          { path: "devices/:serial", element: <DeviceDetailPage /> },
          { path: "alerts", element: <AlertsPage /> },
          { path: "system", element: <SystemPage /> },
          { path: "account", element: <AccountPage /> },
          {
            path: "users",
            element: (
              <RequireAdmin>
                <UsersPage />
              </RequireAdmin>
            ),
          },
          { path: "*", element: <NotFound /> },
        ],
      },
    ],
  },
]);

export function App() {
  return <RouterProvider router={router} />;
}
