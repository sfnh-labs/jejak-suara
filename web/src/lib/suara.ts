/**
 * "Apa kata mereka?" (/suara): search what tracked figures were quoted saying.
 *
 * PROTOTYPE, local only. It reads jejak.db, since quotes (event_quotes) are not
 * pushed to Neon, and never writes to it: the search index lives in this
 * process's memory and is rebuilt when it is older than REFRESH_MS.
 */
import type { DatabaseSync } from "node:sqlite";
import { groupOf, type GroupId } from "@/lib/groups";
import { lquery, lqueryOne } from "@/lib/localDb";
import { figureImage } from "@/lib/tokoh-images";
import type { SuaraQuote, SuaraResult, SuaraSpeaker } from "@/lib/suaraTypes";

const REFRESH_MS = 30 * 60_000;
export const PAGE = 20;

interface Item extends SuaraQuote { group: GroupId }
interface Index { db: DatabaseSync; items: Map<number, Item>; at: number }

// Kept on globalThis: next dev reloads this module on every edit.
const store = globalThis as unknown as { suaraIndex?: Promise<Index> };

/** Other ways a topic is written, searched together. */
const SAME: string[][] = [
  ["mbg", "makan bergizi gratis", "makan bergizi"],
  ["ikn", "ibu kota nusantara"],
  ["phk", "pemutusan hubungan kerja"],
  ["ump", "upah minimum"],
  ["bbm", "bahan bakar minyak"],
  ["ppn", "pajak pertambahan nilai"],
  ["kopdes", "koperasi desa"],
];

const clean = (s: string) => s.replace(/\s+/g, " ").trim();

async function build(): Promise<Index> {
  // The site's own gate (LIVE in data.ts), in SQLite, plus listed figures only.
  const rows = await lquery<{
    id: number; quote: string; figure_id: string; name: string; role: string | null; positions: string | null;
    event_id: number; event_kind: string; owner: string | null; title: string | null;
    url: string | null; source: string | null; date: string | null;
  }>(
    `SELECT q.id, q.quote, q.figure_id, f.name, f.role, f.positions, e.id AS event_id, e.kind AS event_kind,
            e.figure_id AS owner, e.title, COALESCE(a.url, q.url) AS url, a.source,
            COALESCE(a.published_at, e.event_date) AS date
       FROM event_quotes q
       JOIN figures f ON f.id = q.figure_id AND f.active = 1 AND f.listed = 1
       JOIN events e ON e.id = q.event_id
       LEFT JOIN figures o ON o.id = e.figure_id
       LEFT JOIN articles a ON a.id = q.article_id
       LEFT JOIN curation_suggestions cs ON cs.event_id = e.id
      WHERE e.status IN ('new', 'summarized', 'approved') AND e.curated IS NOT 'rejected'
        AND (e.figure_id IS NULL OR o.active = 1)
        AND (e.curated IS NOT NULL OR COALESCE(cs.auto_hide, 0) = 0)
        AND length(q.quote) >= 25
      ORDER BY date, q.id`
  );
  const { DatabaseSync } = await import("node:sqlite");
  const db = new DatabaseSync(":memory:");
  db.exec("CREATE VIRTUAL TABLE q USING fts5(quote, title, content='', tokenize='unicode61 remove_diacritics 2')");
  const put = db.prepare("INSERT INTO q (rowid, quote, title) VALUES (?, ?, ?)");
  const items = new Map<number, Item>();
  // The same words in several articles are one quote, dated by the first.
  const seen = new Map<string, Item>();
  db.exec("BEGIN");
  for (const r of rows) {
    if (!r.date) continue;
    const quote = clean(r.quote);
    const key = `${r.figure_id}|${quote.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim().slice(0, 70)}`;
    const first = seen.get(key);
    if (first) {
      if (r.source && !first.outlets.includes(r.source)) first.outlets.push(r.source);
      continue;
    }
    const item: Item = {
      id: r.id, quote, figure: r.figure_id, name: r.name, role: r.role ?? "", avatar: figureImage(r.figure_id, "avatar") ?? null,
      date: r.date, month: wibMonth(r.date), title: r.title ?? "", url: r.url && /^https?:\/\//.test(r.url) ? r.url : null,
      outlets: r.source ? [r.source] : [],
      record: r.event_kind === "record" && r.owner ? `/tokoh/${r.owner}/${r.event_id}` : null,
      group: groupOf({ id: r.figure_id, role: r.role ?? "", positions: r.positions }),
    };
    seen.set(key, item);
    items.set(r.id, item);
    put.run(r.id, quote, item.title);
  }
  db.exec("COMMIT");
  return { db, items, at: Date.now() };
}

function wibMonth(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso.slice(0, 7) : new Date(d.getTime() + 7 * 3_600_000).toISOString().slice(0, 7);
}

async function index(): Promise<Index> {
  const current = store.suaraIndex;
  if (current && Date.now() - (await current).at < REFRESH_MS) return current;
  store.suaraIndex = build();
  store.suaraIndex.catch(() => { store.suaraIndex = undefined; });
  return store.suaraIndex;
}

/** The phrases a search covers: as typed, and the topic's other spellings. */
export function phrasesOf(q: string): string[] {
  const typed = clean(q.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " "));
  if (typed.length < 2) return [];
  return SAME.find((s) => s.includes(typed)) ?? [typed];
}

export interface Search {
  q: string;
  /** Figures picked, months from/to (inclusive, YYYY-MM), group. */
  figures: string[];
  from: string | null;
  to: string | null;
  group: GroupId | null;
  /** Also quotes that don't say the word, from news whose title does. */
  wide: boolean;
  oldest: boolean;
  offset: number;
}

export async function searchQuotes(s: Search): Promise<SuaraResult> {
  const phrases = phrasesOf(s.q);
  const empty: SuaraResult = { phrases, total: 0, months: [], speakers: [], quotes: [], ends: null, perFigure: {} };
  if (!phrases.length) return empty;
  const { db, items } = await index();
  // Every word must appear, the last as a prefix; a listed spelling as a phrase.
  const match = phrases.map((p) => {
    const w = p.split(" ").map((x) => `"${x}"`);
    return phrases.length > 1 ? `(${w.join(" + ")}${p.length > 4 ? " *" : ""})` : `(${w.join(" AND ")} *)`;
  }).join(" OR ");
  const hits = (db.prepare("SELECT rowid AS id FROM q WHERE q MATCH ?").all(s.wide ? match : `{quote} : (${match})`) as { id: number }[])
    .map((h) => items.get(h.id)!)
    .filter((i) => !s.group || i.group === s.group);

  const inMonths = (i: Item) => (!s.from || i.month >= s.from) && (!s.to || i.month <= s.to);
  const picked = (i: Item) => !s.figures.length || s.figures.includes(i.figure);

  // Each control counts what the others leave, so no choice leads nowhere.
  const byMonth = new Map<string, number>();
  for (const i of hits) if (picked(i)) byMonth.set(i.month, (byMonth.get(i.month) ?? 0) + 1);
  const bySpeaker = new Map<string, SuaraSpeaker>();
  for (const i of hits) {
    if (!inMonths(i)) continue;
    const sp = bySpeaker.get(i.figure);
    if (sp) sp.count++;
    else bySpeaker.set(i.figure, { id: i.figure, name: i.name, role: i.role, avatar: i.avatar, count: 1 });
  }
  const rows = hits.filter((i) => inMonths(i) && picked(i)).sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
  const ends: SuaraResult["ends"] = s.figures.length === 1 && rows.length > 1 ? [rows[0], rows[rows.length - 1]] : null;
  const ordered = s.oldest ? rows : [...rows].reverse();
  const perFigure: Record<string, SuaraQuote[]> = {};
  if (s.figures.length > 1) for (const f of s.figures) perFigure[f] = ordered.filter((i) => i.figure === f).slice(0, 12);
  return {
    phrases, total: rows.length,
    months: [...byMonth].sort(([a], [b]) => a.localeCompare(b)).map(([month, count]) => ({ month, count })),
    speakers: [...bySpeaker.values()].sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, "id")),
    quotes: ordered.slice(s.offset, s.offset + PAGE), ends, perFigure,
  };
}

/** The article's text around a quote, or null when the quote isn't found in it. */
export async function quoteContext(id: number): Promise<{ before: string; quote: string; after: string } | null> {
  const r = await lqueryOne<{ quote: string; body: string | null }>(
    `SELECT q.quote, a.body FROM event_quotes q JOIN articles a ON a.id = q.article_id WHERE q.id = ?`, [id]);
  if (!r?.body) return null;
  const body = clean(r.body), quote = clean(r.quote);
  const at = body.indexOf(quote);
  if (at < 0) return null;
  const from = Math.max(0, at - 260), to = Math.min(body.length, at + quote.length + 260);
  return {
    before: (from > 0 ? "… " : "") + body.slice(from === 0 ? 0 : body.indexOf(" ", from) + 1, at),
    quote,
    after: body.slice(at + quote.length, to === body.length ? to : body.lastIndexOf(" ", to)) + (to < body.length ? " …" : ""),
  };
}
