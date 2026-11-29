import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { onFirstInteraction } from "@/lib/firstInteraction";

// One country lookup per visit, shared by every component that shows an offer price.
let geoRequest = null;
function visitorCountry() {
  if (!geoRequest) {
    geoRequest = api.get("/geo")
      .then(({ data }) => (data?.country_code || "").toUpperCase())
      .catch(() => { geoRequest = null; return ""; });
  }
  return geoRequest;
}

// Detects whether the visitor is in India (INR pricing) or outside (USD pricing).
// Defaults to India (the primary market). The lookup starts at the visitor's
// first interaction, not at page load: offer prices sit below the first screen
// or in the exit dialog, and a page load must not cost an extra API request
// (each one was also a third-party IP lookup on the server).
export function useOfferRegion() {
  const [inIndia, setInIndia] = useState(true);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let active = true;
    const cancel = onFirstInteraction(() => {
      visitorCountry().then((code) => {
        if (!active) return;
        if (code) setInIndia(code === "IN");
        setReady(true);
      });
    });
    return () => { active = false; cancel(); };
  }, []);
  return { inIndia, ready };
}
