import { useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import { AppLayout } from "@/components/layout/AppLayout";
import { AssistantPage } from "./AssistantPage";
import { ConfirmPage } from "./ConfirmPage";
import { ConflictsPage } from "./ConflictsPage";
import { ForgotPage } from "./ForgotPage";
import { ImportPage } from "./ImportPage";
import { InventoryPage } from "./InventoryPage";
import { JoinPage } from "./JoinPage";
import { LoginPage } from "./LoginPage";
import { MovementsPage } from "./MovementsPage";
import { NewOrderPage } from "./NewOrderPage";
import { OrderPage } from "./OrderPage";
import { OrdersPage } from "./OrdersPage";
import { PendingOrderProvider } from "./pendingOrder";
import { ProductsPage } from "./ProductsPage";
import { RegisterPage } from "./RegisterPage";
import { ResetPage } from "./ResetPage";
import { useSession } from "./session";
import { SuppliersPage } from "./SuppliersPage";
import { TeamPage } from "./TeamPage";

export function App() {
  return (
    <PendingOrderProvider>
      <Screens />
    </PendingOrderProvider>
  );
}

function Screens() {
  const { session, restoring, busy } = useSession();
  const { pathname } = useLocation();
  // Keeps the layout on screen while switching accounts, instead of flashing the login page.
  const [wasSignedIn, setWasSignedIn] = useState(false);
  if (session && !wasSignedIn) setWasSignedIn(true);
  if (!session && !busy && wasSignedIn) setWasSignedIn(false);

  // After a refresh: the cookie may still be there. Asking takes a moment; the login page would only flash.
  if (restoring) return <p className="p-8 text-muted-foreground">Loading…</p>;

  if (pathname === "/reset") return <ResetPage />; // signed in or not: the link is for whoever opens it
  if (!session && !(busy && wasSignedIn)) {
    if (pathname === "/forgot") return <ForgotPage />;
    if (pathname === "/register") return <RegisterPage />;
    if (pathname === "/join") return <JoinPage />;
    if (pathname === "/confirm") return <ConfirmPage />;
    return <LoginPage />;
  }
  return (
    <AppLayout>
      {session && (
        <main className="max-w-6xl p-8">
          <Routes>
            <Route path="/" element={<Navigate to="/orders" replace />} />
            {/* Where someone is right after signing up. */}
            <Route path="/register" element={<Navigate to="/orders" replace />} />
            <Route path="/join" element={<Navigate to="/orders" replace />} />
            <Route path="/confirm" element={<Navigate to="/orders" replace />} />
            <Route path="/forgot" element={<Navigate to="/orders" replace />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/orders/new" element={<NewOrderPage />} />
            <Route path="/orders/:id" element={<OrderPage />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="/assistant" element={<AssistantPage />} />
            <Route path="/movements" element={<MovementsPage />} />
            <Route path="/products" element={<ProductsPage />} />
            <Route path="/suppliers" element={<SuppliersPage />} />
            <Route path="/conflicts" element={<ConflictsPage />} />
            <Route path="/import" element={<ImportPage />} />
            <Route path="/team" element={<TeamPage />} />
            <Route path="*" element={<p>Page not found.</p>} />
          </Routes>
        </main>
      )}
    </AppLayout>
  );
}
