// Next's link and address bar, inside a frame that has neither.
import { useEffect, useState } from "react";

let query = "";
const heard = new Set<() => void>();
const set = (_: unknown, __: string, url: string) => { query = url.split("?")[1] ?? ""; heard.forEach((f) => f()); };
/** Stands in for window.history. */
export const __history = { pushState: set, replaceState: set };
export function useSearchParams() {
  const [q, setQ] = useState(query);
  useEffect(() => { const f = () => setQ(query); heard.add(f); return () => { heard.delete(f); }; }, []);
  return new URLSearchParams(q);
}
/** The canvas has a board for the home page only; other links are plain words. */
export default function Link({ href, children, ...rest }: { href: string; children: React.ReactNode; className?: string }) {
  return href === "/" ? <a href="Main.dc.html" {...rest}>{children}</a> : <span {...rest}>{children}</span>;
}
