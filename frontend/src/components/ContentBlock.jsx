import { useEffect, useState } from "react";
import Markdown from "@/components/Markdown";
import { api } from "@/lib/api";
import { bootstrapIsHydrating, bootstrapIsLive, liveBootstrapData } from "@/seo/bootstrap";

// Admin-written copy for one page (Admin → Page content): an introduction, extra
// sections shown above the FAQ, and extra questions. See backend/content_blocks.py.
//
// The server renders the same block into the HTML of the page and delivers it in
// the page data, so no request is made when a page is opened directly. After
// client-side navigation the block is fetched once.
export function useContentBlock(path, delivered) {
  // `delivered`: the block when it arrives inside another payload (location pages).
  const fromPage = delivered !== undefined;
  const [block, setBlock] = useState(() => {
    if (fromPage) return delivered || null;
    return bootstrapIsHydrating() ? null : (liveBootstrapData("contentBlock") || null);
  });
  useEffect(() => {
    if (fromPage) { setBlock(delivered || null); return undefined; }
    if (!path) { setBlock(null); return undefined; }
    if (bootstrapIsLive()) { setBlock(liveBootstrapData("contentBlock") || null); return undefined; }
    let active = true;
    api.get("/content-block", { params: { path } })
      .then(({ data }) => { if (active) setBlock(data?.block || null); })
      .catch(() => { if (active) setBlock(null); });
    return () => { active = false; };
  }, [path, fromPage, delivered]);
  return block;
}

export const blockFaqs = (block) => (Array.isArray(block?.custom_faqs) ? block.custom_faqs.filter((f) => f && f.q && f.a) : []);

// Page questions with the admin-written ones first (no duplicates by question).
export function mergeFaqs(block, faqs) {
  const custom = blockFaqs(block);
  const seen = new Set(custom.map((f) => f.q));
  return [...custom, ...(faqs || []).filter((f) => f && !seen.has(f.q))];
}

const shell = "mx-auto max-w-[1400px] px-5 md:px-10";
const prose = "max-w-3xl space-y-5 text-lg text-ink/80 leading-relaxed";

// The wrappers carry data-rf-content-* markers: on prerendered pages the server
// fills exactly these elements with the block before the script runs.
export function ContentIntro({ block }) {
  const text = block?.custom_intro_md;
  return (
    <div data-rf-content-intro="true">
      {text ? <section className={`${shell} pb-14`} data-testid="content-block-intro"><div className={prose}><Markdown>{text}</Markdown></div></section> : null}
    </div>
  );
}

export function ContentSections({ block }) {
  const text = block?.custom_sections_md;
  return (
    <div data-rf-content-sections="true">
      {text ? <section className={`${shell} py-16 md:py-20`} data-testid="content-block-sections"><div className={prose}><Markdown>{text}</Markdown></div></section> : null}
    </div>
  );
}

// Empty in the app (the page lists the merged questions itself); the server
// places the admin-written questions here in the prerendered HTML.
export function ContentFaqSlot() {
  return <div data-rf-content-faqs="true" />;
}
