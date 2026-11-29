import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { HelmetProvider } from "react-helmet-async";
import { Toaster } from "sonner";
import "@/index.css";
import App from "@/App";
import { setSiteConfig } from "@/lib/siteConfig";
import { AuthProvider } from "@/context/AuthContext";
import { SettingsProvider } from "@/context/SettingsContext";
import { bootstrapSettings } from "@/seo/bootstrap";
import { captureServedHead } from "@/components/HeadHandover";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 60_000, refetchOnWindowFocus: false } },
});

function Notifications() {
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => { setMounted(true); }, []);
  return mounted ? <Toaster position="top-center" richColors /> : null;
}

const element = document.getElementById("root");
const payload = globalThis.__RF_BOOTSTRAP__;
// Hydration starts from the settings the markup was built with; a fresh mount
// starts from the current settings the server delivered with the page.
const initialSettings = bootstrapSettings();
if (initialSettings) setSiteConfig(initialSettings);
const app = (
  <React.StrictMode>
    <HelmetProvider>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          <SettingsProvider>
            <App />
          </SettingsProvider>
          <Notifications />
        </AuthProvider>
      </QueryClientProvider>
    </HelmetProvider>
  </React.StrictMode>
);
if (payload?.renderedBy === "react" && element.hasChildNodes()) ReactDOM.hydrateRoot(element, app);
else {
  // Fresh mount: the app renders its own head tags; the served copies are
  // removed once those are in place (components/HeadHandover.jsx).
  captureServedHead();
  ReactDOM.createRoot(element).render(app);
}
