// The /suara routes, answered from the data packed beside this script.
import { comic } from "@/lib/suara";

const pack = (window as any).__suara as { stages: any[]; cerita: Record<string, any>; catatan: Record<string, any>; pool: Record<string, number[]>; items: any[]; pictures: Record<string, string> };
const urls = new Map<string, string>();
function picture(path: string): string {
  if (!urls.has(path)) {
    const raw = atob(pack.pictures[path] ?? "");
    urls.set(path, URL.createObjectURL(new Blob([Uint8Array.from(raw, (c) => c.charCodeAt(0))], { type: "image/webp" })));
  }
  return urls.get(path)!;
}
const ready = <T,>(x: T): T => JSON.parse(JSON.stringify(x), (_, v) => (typeof v === "string" && v.startsWith("/images/") ? picture(v) : v));

// The comic is made here by the site's own code; only its search is replaced, by each topic's list.
let topic = "", turn: Promise<unknown> = Promise.resolve();
(globalThis as any).suaraIndex2 = Promise.resolve({
  db: { prepare: () => ({ all: () => (pack.pool[topic] ?? []).map((id) => ({ id })) }) },
  items: new Map(pack.items.map((i) => [i.id, i])), at: Infinity,
});

export const stages = () => ready(pack.stages);
export async function __fetch(url: string) {
  const [path, search] = url.split("?"), p = new URLSearchParams(search), q = p.get("q") ?? "", tokoh = p.get("tokoh") ?? "";
  let found: unknown = null;
  if (path.endsWith("/cerita")) found = pack.cerita[`${q}|${tokoh}`];
  else if (path.endsWith("/catatan")) found = pack.catatan[p.get("id") ?? ""];
  else if (path.endsWith("/komik")) {
    const mine = turn.then(() => { topic = q; return comic(q, tokoh.split(",").filter(Boolean), Number(p.get("acak")) || 1, Number(p.get("isi")) || 3); });
    turn = mine.catch(() => null);
    found = await mine;
  }
  return { ok: !!found, json: async () => ready(found) };
}
