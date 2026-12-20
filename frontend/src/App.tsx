import { useState } from "react";
import { Route, Routes } from "react-router";
import { Header } from "./Header";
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
            <Route path="/" element={<p>Signed in. The screens come next.</p>} />
            <Route path="*" element={<p>Page not found.</p>} />
          </Routes>
        </main>
      )}
    </>
  );
}
