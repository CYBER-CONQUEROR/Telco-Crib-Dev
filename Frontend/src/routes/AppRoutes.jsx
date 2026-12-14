import { Navigate, Outlet, Route, Routes } from "react-router-dom";
import LoadingSpinner from "../components/common/LoadingSpinner";
import { useAuth } from "../hooks/useAuth";
import AuthLayout from "../layouts/AuthLayout";
import LoginErrorPage from "../pages/auth/LoginErrorPage";
import LoginPage from "../pages/auth/LoginPage";
import FinancialOverviewPage from "../pages/financial/FinancialOverviewPage";
import ProtectedRoute from "./ProtectedRoute";

function EntryRedirect() {
  const { user } = useAuth();
  return <Navigate to={user ? "/financial-overview" : "/login"} replace />;
}

function GuestRoute() {
  const { user } = useAuth();
  return user ? <Navigate to="/financial-overview" replace /> : <Outlet />;
}

function SessionGate() {
  const { initializing } = useAuth();
  return initializing ? (
    <p className="session-loading" role="status">
      <LoadingSpinner /> Checking session…
    </p>
  ) : (
    <Outlet />
  );
}

export default function AppRoutes() {
  return (
    <Routes>
      <Route element={<SessionGate />}>
        <Route element={<AuthLayout />}>
          <Route path="/" element={<EntryRedirect />} />
          <Route element={<GuestRoute />}>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/login-error" element={<LoginErrorPage />} />
          </Route>
          <Route path="*" element={<EntryRedirect />} />
        </Route>
        <Route element={<ProtectedRoute />}>
          <Route
            path="/financial-overview/:section?"
            element={<FinancialOverviewPage />}
          />
        </Route>
      </Route>
    </Routes>
  );
}
