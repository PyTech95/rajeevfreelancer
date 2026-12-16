import { RefreshCw } from "lucide-react";

// Shown when page data could not be loaded after client-side navigation (network
// or server trouble). It is deliberately NOT the "not found" view and sets no
// robots tag: a real page must never present itself as missing or noindex
// because one request failed.
export default function LoadError({ onRetry, what = "this page" }) {
  return (
    <div className="min-h-[60vh] flex items-center" role="alert" data-testid="load-error">
      <div className="mx-auto max-w-[1400px] w-full px-5 md:px-10 pt-32">
        <h1 className="font-heading font-extrabold tracking-tighter text-3xl sm:text-4xl">We couldn&apos;t load {what} just now.</h1>
        <p className="mt-4 max-w-md text-ink/70">The page exists; the connection or the server was busy for a moment. Please try again.</p>
        <button type="button" onClick={onRetry} data-testid="load-error-retry" className="mt-7 inline-flex items-center gap-2 rounded-full bg-ink px-6 py-3 font-medium text-white hover:bg-brand transition-colors">
          <RefreshCw className="h-4 w-4" /> Try again
        </button>
      </div>
    </div>
  );
}
