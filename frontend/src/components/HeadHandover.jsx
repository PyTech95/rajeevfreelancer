import { useEffect } from "react";

// Pages that the app mounts fresh instead of hydrating (service/place pages,
// articles, the live home page, a hub with admin-written copy) arrive with
// their own <title>, description, robots, canonical, social and schema tags.
// The app renders the same tags itself, so the document carried every tag
// twice. Two copies that agree are only untidy; two that disagree (an "index"
// from the server next to a "noindex" from the app) are read by search engines
// as noindex. Once the app's own tags are in place, the served copies are
// removed, so the page has exactly one of each.
//
// Prerendered pages that are hydrated never get a second set; nothing happens there.
const MANAGED = [
  "title", 'meta[name="description"]', 'meta[name="robots"]', 'link[rel="canonical"]', 'link[rel="alternate"][hreflang]',
  'meta[property^="og:"]', 'meta[name^="twitter:"]', 'meta[name="google-site-verification"]', 'script[type="application/ld+json"]',
].join(",");
let served = null;

// Called once, before the app mounts fresh: remember the tags the server sent.
export function captureServedHead() {
  if (typeof document === "undefined") return;
  served = [...document.head.querySelectorAll(MANAGED)];
}

export default function HeadHandover() {
  useEffect(() => {
    if (!served || !served.length) return undefined;
    let frame = 0;
    let tries = 0;
    const own = (selector) => [...document.head.querySelectorAll(selector)].some((node) => !served.includes(node));
    const handOver = () => {
      // Only when the app has put its own title and robots tag into the head.
      if (own("title") && own('meta[name="robots"]')) {
        served.forEach((node) => node.remove());
        served = null;
        return;
      }
      tries += 1;
      if (tries < 40) frame = window.requestAnimationFrame(handOver);
    };
    handOver();
    return () => window.cancelAnimationFrame(frame);
  }, []);
  return null;
}
