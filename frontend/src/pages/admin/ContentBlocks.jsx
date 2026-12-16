import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ChevronDown, ExternalLink, FileText, Loader2, Plus, Trash2, Upload } from "lucide-react";
import { api, formatApiErrorDetail } from "@/lib/api";
import { SERVICES, NCR_AREAS, PRIORITY_SERVICES } from "@/data/site";
import { canonicalServicePath } from "@/seo/canonicalPath";

// Admin → Page content. Unique copy for a service hub, /delhi-ncr or any
// service/place page, without a code change or a deployment: an introduction,
// extra sections shown above the FAQ, and extra questions (see
// backend/content_blocks.py). Markdown only; raw HTML is removed on save.
const field = "w-full rounded-lg border border-line bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/15";
const label = "flex flex-col gap-1 text-xs font-mono uppercase tracking-wide text-muted-foreground";
const EMPTY = { custom_intro_md: "", custom_sections_md: "", custom_faqs: [] };

// Quick picks: the pages this feature exists for.
const QUICK = [
  { group: "Hubs", items: [{ label: "Delhi NCR", path: "/delhi-ncr" }, ...SERVICES.map((s) => ({ label: s.navLabel || s.short, path: canonicalServicePath(`/${s.slug}`) }))] },
  ...PRIORITY_SERVICES.map((s) => ({
    group: `${s.navLabel} · NCR cities`,
    items: NCR_AREAS.slice(0, 6).map((a) => ({ label: a.city, path: canonicalServicePath(`/${s.slug}/${a.slug}`) })),
  })),
];

const errorText = (err, fallback) => formatApiErrorDetail(err?.response?.data?.detail) || fallback;

export default function ContentBlocks() {
  const [open, setOpen] = useState(false);
  const [blocks, setBlocks] = useState([]);
  const [limits, setLimits] = useState({ intro: 6000, sections: 40000, faqs: 12 });
  const [address, setAddress] = useState("");
  const [page, setPage] = useState(null);
  const [form, setForm] = useState(EMPTY);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState("");
  const [importing, setImporting] = useState(false);
  const [importText, setImportText] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);

  const refresh = async () => {
    try {
      const { data } = await api.get("/admin/content-blocks");
      setBlocks(data.blocks || []);
      if (data.limits) setLimits(data.limits);
    } catch { /* the list is a convenience; editing still works */ }
  };
  useEffect(() => { if (open) refresh(); }, [open]);

  const load = async (value) => {
    const target = String(value ?? address).trim();
    if (!target) return toast.error("Enter a page address first.");
    setBusy("load");
    try {
      const { data } = await api.get("/admin/content-blocks/item", { params: { path: target } });
      setPage(data.page);
      setConfirmRemove(false);
      setAddress(data.page.path);
      setForm({ custom_intro_md: data.block.custom_intro_md || "", custom_sections_md: data.block.custom_sections_md || "", custom_faqs: data.block.custom_faqs || [] });
      setSaved(Boolean(data.saved));
    } catch (err) {
      setPage(null);
      toast.error(errorText(err, "This page could not be loaded."));
    } finally { setBusy(""); }
  };

  const save = async () => {
    if (!page) return;
    setBusy("save");
    try {
      const { data } = await api.put("/admin/content-blocks/item", { path: page.path, ...form, custom_faqs: form.custom_faqs.filter((f) => f.q?.trim() || f.a?.trim()) });
      setSaved(!data.deleted);
      if (data.block) setForm({ custom_intro_md: data.block.custom_intro_md, custom_sections_md: data.block.custom_sections_md, custom_faqs: data.block.custom_faqs });
      toast.success(data.deleted ? "Empty block removed; the page shows its standard content." : "Saved. The page shows the new copy now.");
      refresh();
    } catch (err) { toast.error(errorText(err, "The block could not be saved.")); }
    finally { setBusy(""); }
  };

  const remove = async () => {
    if (!page || !saved) return;
    // Two clicks instead of a browser dialog (dialogs block browser automation).
    if (!confirmRemove) { setConfirmRemove(true); return; }
    setConfirmRemove(false);
    setBusy("remove");
    try {
      await api.delete("/admin/content-blocks/item", { params: { path: page.path } });
      setForm(EMPTY); setSaved(false);
      toast.success("Custom copy removed.");
      refresh();
    } catch (err) { toast.error(errorText(err, "The block could not be removed.")); }
    finally { setBusy(""); }
  };

  const importBlocks = async () => {
    let parsed;
    try { parsed = JSON.parse(importText); } catch { return toast.error("That is not valid JSON."); }
    const list = Array.isArray(parsed) ? parsed : parsed?.blocks;
    if (!Array.isArray(list) || !list.length) return toast.error('Paste a JSON list: [{"path": "/…", "custom_intro_md": "…", "custom_sections_md": "…", "custom_faqs": [{"q": "…", "a": "…"}]}]');
    setBusy("import");
    try {
      const { data } = await api.put("/admin/content-blocks/bulk", { blocks: list });
      toast.success(`Saved ${data.saved.length} page${data.saved.length === 1 ? "" : "s"}${data.removed.length ? `, removed ${data.removed.length}` : ""}.`);
      setImportText(""); setImporting(false);
      refresh();
    } catch (err) { toast.error(errorText(err, "Nothing was saved: the import contains an invalid entry.")); }
    finally { setBusy(""); }
  };

  const setFaq = (index, key, value) => setForm((f) => ({ ...f, custom_faqs: f.custom_faqs.map((row, i) => (i === index ? { ...row, [key]: value } : row)) }));
  const count = (text) => String(text || "").length.toLocaleString("en-IN");

  return (
    <div data-testid="content-blocks" id="admin-content-blocks" className="mt-8 rounded-2xl border border-line bg-white p-6 scroll-mt-6">
      <button onClick={() => setOpen((v) => !v)} className="flex w-full items-center justify-between" data-testid="content-blocks-toggle">
        <span className="flex items-center gap-2 font-heading font-bold"><FileText className="h-4 w-4 text-brand" /> Page content (hubs, Delhi NCR and city pages)</span>
        <ChevronDown className={`h-5 w-5 text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div className="mt-6 space-y-8">
          <p className="max-w-3xl text-sm text-ink/70 leading-relaxed">
            Add unique copy to a service hub, the Delhi NCR page or any service + city page. It appears on the page straight after saving, in the page itself and in the HTML search engines read. The page&apos;s existing title, description and text stay as they are. Write in Markdown (## heading, **bold**, - list, [link](/path)); HTML is removed.
          </p>

          <div>
            <p className="text-sm font-heading font-bold text-ink/80">1. Choose the page</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <input data-testid="content-block-path" value={address} onChange={(e) => setAddress(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") load(); }} placeholder="/freelancer-app-developer/gurgaon-india or the full page URL" className={`${field} max-w-xl`} />
              <button data-testid="content-block-load" onClick={() => load()} disabled={busy === "load"} className="inline-flex items-center gap-2 rounded-full bg-ink px-5 py-2 text-sm font-medium text-white hover:bg-brand transition-colors disabled:opacity-50">
                {busy === "load" && <Loader2 className="h-4 w-4 animate-spin" />} Open
              </button>
            </div>
            <div className="mt-4 space-y-2">
              {QUICK.map((group) => (
                <div key={group.group} className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-xs">
                  <span className="w-44 shrink-0 font-mono uppercase tracking-wide text-muted-foreground">{group.group}</span>
                  {group.items.map((item) => {
                    const has = blocks.some((b) => b.path === item.path);
                    return <button key={item.path} onClick={() => load(item.path)} title={item.path} className={`rounded-full border px-3 py-1 hover:border-ink ${has ? "border-brand/40 bg-brand/5 text-brand" : "border-line text-ink/70"}`}>{item.label}{has ? " ✓" : ""}</button>;
                  })}
                </div>
              ))}
            </div>
          </div>

          {page && (
            <div data-testid="content-block-editor">
              <p className="text-sm font-heading font-bold text-ink/80">2. Write the copy for <a href={page.path} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-brand underline underline-offset-4">{page.path} <ExternalLink className="h-3.5 w-3.5" /></a></p>
              <p className="mt-1 text-xs text-muted-foreground">{page.title}{page.indexable === false ? " · this page is currently not indexable (noindex)" : ""}{saved ? " · custom copy is live" : " · no custom copy yet"}</p>

              <div className="mt-4 grid gap-5">
                <label className={label}>
                  Introduction (shown under the page introduction) · {count(form.custom_intro_md)} / {Number(limits.intro).toLocaleString("en-IN")}
                  <textarea data-testid="content-block-intro" rows={6} value={form.custom_intro_md} onChange={(e) => setForm((f) => ({ ...f, custom_intro_md: e.target.value }))} className={`${field} font-sans normal-case tracking-normal text-ink`} placeholder="Two or three paragraphs written for this page only." />
                </label>
                <label className={label}>
                  Sections (shown above the FAQ; start each with ## Heading) · {count(form.custom_sections_md)} / {Number(limits.sections).toLocaleString("en-IN")}
                  <textarea data-testid="content-block-sections" rows={14} value={form.custom_sections_md} onChange={(e) => setForm((f) => ({ ...f, custom_sections_md: e.target.value }))} className={`${field} font-sans normal-case tracking-normal text-ink`} placeholder={"## What businesses here ask for\n\nText…\n\n## Meeting in person\n\nText…"} />
                </label>

                <div>
                  <p className="text-xs font-mono uppercase tracking-wide text-muted-foreground">Questions (shown first in the FAQ and in its search markup) · {form.custom_faqs.length} / {limits.faqs}</p>
                  <div className="mt-3 space-y-3">
                    {form.custom_faqs.map((faq, index) => (
                      <div key={index} className="rounded-xl border border-line p-3" data-testid={`content-block-faq-${index}`}>
                        <div className="flex items-start gap-2">
                          <input value={faq.q || ""} onChange={(e) => setFaq(index, "q", e.target.value)} placeholder="Question" className={field} />
                          <button onClick={() => setForm((f) => ({ ...f, custom_faqs: f.custom_faqs.filter((_, i) => i !== index) }))} aria-label="Remove question" className="mt-1 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line text-ink/60 hover:border-red-400 hover:text-red-600"><Trash2 className="h-4 w-4" /></button>
                        </div>
                        <textarea rows={2} value={faq.a || ""} onChange={(e) => setFaq(index, "a", e.target.value)} placeholder="Answer" className={`${field} mt-2`} />
                      </div>
                    ))}
                  </div>
                  <button data-testid="content-block-add-faq" onClick={() => setForm((f) => ({ ...f, custom_faqs: [...f.custom_faqs, { q: "", a: "" }] }))} disabled={form.custom_faqs.length >= limits.faqs} className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-1.5 text-sm hover:border-ink disabled:opacity-40"><Plus className="h-4 w-4" /> Add a question</button>
                </div>
              </div>

              <div className="mt-6 flex flex-wrap items-center justify-end gap-3">
                {saved && <button data-testid="content-block-remove" onClick={remove} disabled={busy === "remove"} className="inline-flex items-center gap-2 rounded-full border border-line px-5 py-2.5 text-sm font-medium text-ink/70 hover:border-red-400 hover:text-red-600 disabled:opacity-50"><Trash2 className="h-4 w-4" /> {confirmRemove ? "Click again to remove (the page keeps its standard content)" : "Remove custom copy"}</button>}
                <button data-testid="content-block-save" onClick={save} disabled={busy === "save"} className="inline-flex items-center gap-2 rounded-full bg-brand px-6 py-2.5 text-sm font-medium text-white hover:bg-ink transition-colors disabled:opacity-50">
                  {busy === "save" && <Loader2 className="h-4 w-4 animate-spin" />} Save and publish
                </button>
              </div>
            </div>
          )}

          <div className="border-t border-line pt-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm font-heading font-bold text-ink/80">Pages with custom copy ({blocks.length})</p>
              <button data-testid="content-block-import-toggle" onClick={() => setImporting((v) => !v)} className="inline-flex items-center gap-1.5 rounded-full border border-line px-4 py-1.5 text-sm hover:border-ink"><Upload className="h-4 w-4" /> Import several pages</button>
            </div>
            {importing && (
              <div className="mt-4" data-testid="content-block-import">
                <p className="text-xs text-muted-foreground">Paste a JSON list of blocks. Every entry is checked first; nothing is saved if one of them is invalid.</p>
                <textarea rows={8} value={importText} onChange={(e) => setImportText(e.target.value)} className={`${field} mt-2 font-mono text-xs`} placeholder={'[{"path": "/freelancer-app-developer/gurgaon-india", "custom_intro_md": "…", "custom_sections_md": "## …", "custom_faqs": [{"q": "…", "a": "…"}]}]'} />
                <div className="mt-3 flex justify-end">
                  <button data-testid="content-block-import-save" onClick={importBlocks} disabled={busy === "import" || !importText.trim()} className="inline-flex items-center gap-2 rounded-full bg-brand px-5 py-2 text-sm font-medium text-white hover:bg-ink transition-colors disabled:opacity-50">
                    {busy === "import" && <Loader2 className="h-4 w-4 animate-spin" />} Check and save all
                  </button>
                </div>
              </div>
            )}
            {blocks.length > 0 && (
              <ul className="mt-4 divide-y divide-line rounded-xl border border-line text-sm">
                {blocks.map((b) => (
                  <li key={b.path} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
                    <button onClick={() => load(b.path)} className="font-medium text-ink hover:text-brand text-left">{b.path}</button>
                    <span className="text-xs text-muted-foreground">{b.intro_chars + b.sections_chars} characters · {b.faqs} question{b.faqs === 1 ? "" : "s"}{b.updated_at ? ` · ${String(b.updated_at).slice(0, 10)}` : ""}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
