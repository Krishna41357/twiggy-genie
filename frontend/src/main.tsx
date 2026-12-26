import "@fontsource/baloo-2/600.css";
import "@fontsource/baloo-2/700.css";
import "@fontsource/mukta/400.css";
import "@fontsource/mukta/600.css";
import "@fontsource/mukta/700.css";
import "./index.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";

import { session } from "./api";
import { GroupPage } from "./components/GroupPage";
import { Home } from "./components/Home";
import { Welcome } from "./components/Welcome";

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

function subscribe(onChange: () => void) {
  const changed = () => {
    queryClient.clear(); // never show one user's data to the next
    onChange();
  };
  window.addEventListener("twiggy-session", changed);
  return () => window.removeEventListener("twiggy-session", changed);
}

function App() {
  const token = useSyncExternalStore(subscribe, () => session.token);
  return token ? <Home key={token} /> : <Welcome />;
}

// Friends open a group order with ?group=<id> and need no account.
const groupId = new URLSearchParams(location.search).get("group");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      {groupId ? <GroupPage id={groupId} /> : <App />}
    </QueryClientProvider>
  </StrictMode>,
);
