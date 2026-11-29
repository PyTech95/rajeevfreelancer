import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Link from "@/components/CanonicalLink";

// One Markdown look for articles and admin-written page copy. Raw HTML is never
// rendered (skipHtml); internal links go through CanonicalLink, so they always
// point at the primary URL of the page they name.
export const MD = {
  h2: (p) => <h2 className="mt-12 font-heading text-2xl md:text-3xl font-bold tracking-tight text-ink" {...p} />,
  h3: (p) => <h3 className="mt-8 font-heading text-xl font-bold tracking-tight text-ink" {...p} />,
  h4: (p) => <h4 className="mt-6 font-heading text-lg font-bold text-ink" {...p} />,
  p: (p) => <p className="leading-relaxed" {...p} />,
  ul: (p) => <ul className="list-disc pl-6 space-y-2" {...p} />,
  ol: (p) => <ol className="list-decimal pl-6 space-y-2" {...p} />,
  a: ({ href = "", ...rest }) => href.startsWith("/") ? <Link to={href} className="text-brand underline underline-offset-4 hover:text-ink" {...rest} /> : <a href={href} rel="noopener noreferrer" className="text-brand underline underline-offset-4 hover:text-ink" {...rest} />,
  strong: (p) => <strong className="font-semibold text-ink" {...p} />,
  blockquote: (p) => <blockquote className="border-l-4 border-brand/40 pl-5 italic text-ink/70" {...p} />,
  img: () => null,
};

export default function Markdown({ children }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD} skipHtml>{String(children || "")}</ReactMarkdown>;
}
