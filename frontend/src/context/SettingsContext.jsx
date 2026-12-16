import { createContext, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { bootstrapSettings, liveBootstrapSettings } from "@/seo/bootstrap";
import { SITE_DEFAULTS, setSiteConfig, initTracking } from "@/lib/siteConfig";

const SettingsContext = createContext(SITE_DEFAULTS);

export function SettingsProvider({ children }) {
  const [settings, setSettings] = useState(() => bootstrapSettings() || SITE_DEFAULTS);

  useEffect(() => {
    let alive = true;
    const apply = (data) => {
      if (!alive) return;
      setSiteConfig(data);
      setSettings(data);
      initTracking();
    };
    // The server puts the current settings into every page it serves, so a
    // normal page load needs no /api/settings request (one request per page).
    const delivered = liveBootstrapSettings();
    if (delivered) apply(delivered);
    else api.get("/settings").then(({ data }) => apply(data)).catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  return <SettingsContext.Provider value={settings}>{children}</SettingsContext.Provider>;
}

export const useSiteSettings = () => useContext(SettingsContext);
