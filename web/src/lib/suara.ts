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
import { PERISTIWA_IMAGES, peristiwaImage } from "@/lib/peristiwa-images";
import { figureImage } from "@/lib/tokoh-images";
import type { Stage, Story, SuaraQuote, SuaraResult, SuaraSpeaker } from "@/lib/suaraTypes";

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
  ["harga pangan", "harga beras", "harga cabai", "harga telur", "harga minyak goreng"],
  ["sepak bola", "sepakbola", "timnas", "piala dunia"],
];

/** The wall: a word or two over one of the site's own illustrations. */
const WALL: { q: string; label: string; image: number }[] = [
  { q: "MBG", label: "Makan Bergizi", image: 17372 },
  { q: "korupsi", label: "Korupsi", image: 15436 },
  { q: "banjir", label: "Banjir", image: 16378 },
  { q: "harga pangan", label: "Harga Pangan", image: 14926 },
  { q: "guru", label: "Guru", image: 18858 },
  { q: "ijazah", label: "Ijazah", image: 23321 },
  { q: "BBM", label: "BBM", image: 23352 },
  { q: "IKN", label: "IKN", image: 1372 },
  { q: "tarif", label: "Tarif", image: 22531 },
  { q: "buruh", label: "Buruh", image: 21641 },
  { q: "sekolah rakyat", label: "Sekolah Rakyat", image: 1558 },
  { q: "sepak bola", label: "Sepak Bola", image: 22472 },
];
const FACES = 16;
/** What a face says in passing: whole, and short enough to read as it floats by. */
const PASSING = 95;
/** Quotes in one person's story, and the length that reads at a glance. */
const SCENES = 10, SHORT = 150, LONGER = 260;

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

/** Quotes on a topic, oldest first. `wide`: also those from news whose title names it. */
async function hitsFor(phrases: string[], wide = false): Promise<Item[]> {
  const { db, items } = await index();
  // Every word must appear, the last as a prefix; a listed spelling as a phrase.
  const match = phrases.map((p) => {
    const w = p.split(" ").map((x) => `"${x}"`);
    return phrases.length > 1 ? `(${w.join(" + ")}${p.length > 4 ? " *" : ""})` : `(${w.join(" AND ")} *)`;
  }).join(" OR ");
  return (db.prepare("SELECT rowid AS id FROM q WHERE q MATCH ?").all(wide ? match : `{quote} : (${match})`) as { id: number }[])
    .map((h) => items.get(h.id)!)
    .sort((x, y) => x.date.localeCompare(y.date) || x.id - y.id);
}

export async function searchQuotes(s: Search): Promise<SuaraResult> {
  const phrases = phrasesOf(s.q);
  if (!phrases.length) return { phrases, total: 0, months: [], speakers: [], quotes: [], ends: null, perFigure: {} };
  const hits = (await hitsFor(phrases, s.wide)).filter((i) => !s.group || i.group === s.group);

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
  const rows = hits.filter((i) => inMonths(i) && picked(i));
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

/** An illustration for a topic: the wall's, or the newest whose file name has its words. */
function topicImage(phrases: string[]): string | null {
  const tile = WALL.find((w) => phrases.includes(w.q.toLowerCase()));
  if (tile) return peristiwaImage(tile.image);
  const slugs = phrases.map((p) => `-${p.replace(/ /g, "-")}`);
  const id = Object.keys(PERISTIWA_IMAGES).map(Number).sort((a, b) => b - a)
    .find((n) => slugs.some((s) => new RegExp(`${s}(?=[-.])`).test(PERISTIWA_IMAGES[n])));
  return id ? peristiwaImage(id) : null;
}

/** At most `n` of a list, evenly along it, the last one always in. */
function spread<T>(list: T[], n: number): T[] {
  return list.length <= n ? list : Array.from({ length: n }, (_, i) => list[Math.round((i * (list.length - 1)) / (n - 1))]);
}

function byFigure(hits: Item[]): Item[][] {
  const m = new Map<string, Item[]>();
  for (const h of hits) m.set(h.figure, [...(m.get(h.figure) ?? []), h]);
  return [...m.values()].sort((a, b) => b.length - a.length || a[0].name.localeCompare(b[0].name, "id"));
}

/** Every topic of the wall, ready to move between without loading. */
export async function deck(): Promise<Stage[]> {
  return Promise.all(WALL.map((w) => stage(w.q)));
}

/** Who talks about a topic, and how much in each month from the first to the last. */
export async function stage(q: string): Promise<Stage> {
  const phrases = phrasesOf(q);
  const hits = phrases.length ? await hitsFor(phrases) : [];
  const label = WALL.find((w) => phrases.includes(w.q.toLowerCase()))?.label ?? clean(q);
  const months: string[] = [];
  if (hits.length) {
    let [y, m] = hits[0].month.split("-").map(Number);
    for (const last = hits[hits.length - 1].month; ; ) {
      const key = `${y}-${String(m).padStart(2, "0")}`;
      months.push(key);
      if (key >= last) break;
      if (++m > 12) { m = 1; y++; }
    }
  }
  const at = new Map(months.map((m, i) => [m, i]));
  const perMonth = (items: Item[]) => {
    const n = Array<number>(months.length).fill(0);
    for (const i of items) n[at.get(i.month)!]++;
    return n;
  };
  const people = byFigure(hits);
  return {
    q: clean(q), label, image: topicImage(phrases), total: hits.length, months, perMonth: perMonth(hits), others: Math.max(0, people.length - FACES),
    faces: people.slice(0, FACES).map((p) => ({
      id: p[0].figure, name: p[0].name, role: p[0].role, avatar: p[0].avatar, count: p.length, perMonth: perMonth(p),
      says: spread(p.filter((i) => i.quote.length <= PASSING), 8).map((i) => ({ text: i.quote, month: at.get(i.month)! })),
    })),
  };
}

/**
 * One person's words on a topic, a few at a time, oldest first: spread evenly
 * over when they spoke, and in each stretch the one most outlets carried.
 * Only short ones, and those whole: a cut quote can say something else.
 */
export async function story(q: string, figure: string): Promise<Story | null> {
  const phrases = phrasesOf(q);
  const all = phrases.length ? (await hitsFor(phrases)).filter((i) => i.figure === figure) : [];
  if (!all.length) return null;
  const upTo = (n: number) => all.filter((i) => i.quote.length <= n);
  const from = [upTo(SHORT), upTo(LONGER), all].find((l) => l.length >= Math.min(3, all.length))!;
  const n = Math.min(SCENES, from.length);
  const quotes = Array.from({ length: n }, (_, i) => {
    const part = from.slice(Math.floor((i * from.length) / n), Math.floor(((i + 1) * from.length) / n));
    return part.reduce((best, x) => (x.outlets.length > best.outlets.length ? x : best));
  });
  const { name, role, avatar } = all[0];
  return { id: figure, name, role, avatar, portrait: figureImage(figure, "portrait"), total: all.length, phrases, quotes };
}
