import { useState } from "react";
import { Navigate, Route, Routes } from "react-router";
import { Header } from "./Header";
import { InventoryPage } from "./InventoryPage";
import { LoginPage } from "./LoginPage";
import { useSession } from "./session";

export function App() {
  const { session, busy } = useSession();
  // Keeps the header on screen while switching accounts, instead of flashing the login page.
  const [wasSignedIn, setWasSignedIn] = useState(false);
  if (session && !wasSignedIn) setWasSignedIn(true);
  if (!session && !busy && wasSignedIn) setWasSignedIn(false);

  if (!session && !(busy && wasSignedIn)) return <LoginPage />;
  return (
    <>
      <Header />
      {session && (
        <main>
          <Routes>
            <Route path="/" element={<Navigate to="/inventory" replace />} />
            <Route path="/inventory" element={<InventoryPage />} />
            <Route path="*" element={<p>Page not found.</p>} />
          </Routes>
        </main>
      )}
    </>
  );
}
