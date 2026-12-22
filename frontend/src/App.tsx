import { useEffect } from "react";

import { AuthProvider } from "./context/AuthContext";
import { useAuth } from "./hooks/useAuth";
import { getNextParamFromLocation, usePathname } from "./lib/router";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";

function AppRoutes() {
  const { isAuthenticated, isLoading } = useAuth();
  const { pathname, navigate } = usePathname();
  const isAuthPage = pathname === "/login" || pathname === "/register";

  useEffect(() => {
    if (isLoading) return;

    if (!isAuthenticated && !isAuthPage) {
      const intended = `${window.location.pathname}${window.location.search}`;
      const nextQuery =
        intended && intended !== "/" ? `?next=${encodeURIComponent(intended)}` : "";
      navigate(`/login${nextQuery}`, { replace: true });
      return;
    }

    if (isAuthenticated && isAuthPage) {
      const target = getNextParamFromLocation();
      navigate(target, { replace: true });
    }
  }, [isAuthenticated, isLoading, isAuthPage, navigate]);

  if (isLoading) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-slate-950 px-6 text-slate-200">
        <div className="text-center">
          <p className="text-xs font-semibold tracking-widest text-sky-400 uppercase">
            TrustLayer AI
          </p>
          <p className="mt-2 text-sm text-slate-400">Restoring session...</p>
        </div>
      </main>
    );
  }

  if (pathname === "/register") {
    if (isAuthenticated) return null;
    return (
      <RegisterPage
        onSuccess={() => navigate("/login")}
        onNavigateLogin={() => navigate("/login")}
      />
    );
  }

  if (pathname === "/login" || !isAuthenticated) {
    if (isAuthenticated) return null;
    return (
      <LoginPage
        onSuccess={() => navigate(getNextParamFromLocation(), { replace: true })}
        onNavigateRegister={() => navigate("/register")}
      />
    );
  }

  return (
    <DashboardPage
      pathname={pathname}
      onNavigate={navigate}
      onLoggedOut={() => navigate("/login", { replace: true })}
    />
  );
}

function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}

export default App;
