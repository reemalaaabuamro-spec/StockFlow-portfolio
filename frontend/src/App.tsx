import { useState } from "react";
import { Navigate, Route, Routes } from "react-router";
import { AppLayout } from "@/components/layout/AppLayout";
import { ConflictsPage } from "./ConflictsPage";
import { ImportPage } from "./ImportPage";
import { InventoryPage } from "./InventoryPage";
import { LoginPage } from "./LoginPage";
import { NewOrderPage } from "./NewOrderPage";
import { OrderPage } from "./OrderPage";
import { OrdersPage } from "./OrdersPage";
import { PendingOrderProvider } from "./pendingOrder";
import { useSession } from "./session";

export function App() {
  return (
    <PendingOrderProvider>
      <Screens />
    </PendingOrderProvider>
  );
}

function Screens() {
  const { session, busy } = useSession();
  // Keeps the layout on screen while switching accounts, instead of flashing the login page.
  const [wasSignedIn, setWasSignedIn] = useState(false);
  if (session && !wasSignedIn) setWasSignedIn(true);
  if (!session && !busy && wasSignedIn) setWasSignedIn(false);

  if (!session && !(busy && wasSignedIn)) return <LoginPage />;
  return (
    <AppLayout>
      {session && (
        <main className="max-w-6xl p-8">
          <Routes>
            <Route path="/" element={<Navigate to="/orders" replace />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/orders/new" element={<NewOrderPage />} />
            <Route path="/orders/:id" element={<OrderPage />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="/conflicts" element={<ConflictsPage />} />
            <Route path="/import" element={<ImportPage />} />
            <Route path="*" element={<p>Page not found.</p>} />
          </Routes>
        </main>
      )}
    </AppLayout>
  );
}
