/**
 * "Apa kata mereka?", the home page: what tracked figures were quoted saying.
 *
 * It reads jejak.db, since quotes (event_quotes) are not pushed to Neon, and
 * never writes to it: the search index lives in this process's memory and is
 * rebuilt when it is older than REFRESH_MS.
 */
import type { DatabaseSync } from "node:sqlite";
import { dice } from "@/lib/dice";
import { groupOf, type GroupId } from "@/lib/groups";
import { lquery, lqueryOne } from "@/lib/localDb";
import { PERISTIWA_IMAGES, peristiwaImage } from "@/lib/peristiwa-images";
import { figureImage } from "@/lib/tokoh-images";
import { withoutTitleRepeats } from "@/components/SummaryList";
import { MIN_FIGURE_SAMPLE, toDisplayScore } from "@/lib/design";
import FACE_AT from "@/lib/tokoh-faces.json";
import type { ComicPage, Detail, Reaction, Stage, Story, SuaraQuote } from "@/lib/suaraTypes";

const REFRESH_MS = 30 * 60_000;

interface Item extends SuaraQuote { group: GroupId; event: number }
interface Index { db: DatabaseSync; items: Map<number, Item>; at: number }

// Kept on globalThis: next dev reloads this module on every edit.
const store = globalThis as unknown as { suaraIndex2?: Promise<Index>; suaraNext?: Promise<void> };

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
/** People on stage in one month, and the quotes each has ready there. */
const FACES = 16, SAYS = 2;
/** What a face says in passing: whole, and short enough to read as it floats by. */
const PASSING = 120;
/** Quotes in one person's story, and the length that reads at a glance. */
const SCENES = 10, SHORT = 150, LONGER = 260;
const COMIC_PAGES = 12;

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
  // The site's own floor for a score: fewer comments than this swing it too far.
  const judged = new Set((await lquery<{ event_id: number }>(
    "SELECT event_id FROM comments WHERE stance IS NOT NULL GROUP BY event_id HAVING count(*) >= ?", [MIN_FIGURE_SAMPLE])).map((r) => r.event_id));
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
      judged: judged.has(r.event_id), event: r.event_id,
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
  const current = store.suaraIndex2;
  if (!current) {
    const first = store.suaraIndex2 = build();
    first.catch(() => { store.suaraIndex2 = undefined; });
    return first;
  }
  const now = await current;
  // An old index still answers while the next one is made, so nobody waits for it.
  if (Date.now() - now.at >= REFRESH_MS && !store.suaraNext) {
    store.suaraNext = build()
      .then((next) => { store.suaraIndex2 = Promise.resolve(next); }, () => {})
      .finally(() => { store.suaraNext = undefined; });
  }
  return now;
}

/** The phrases a search covers: as typed, and the topic's other spellings. */
function phrasesOf(q: string): string[] {
  const typed = clean(q.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " "));
  if (typed.length < 2) return [];
  return SAME.find((s) => s.includes(typed)) ?? [typed];
}

/** Quotes on a topic, oldest first. */
async function hitsFor(phrases: string[]): Promise<Item[]> {
  const { db, items } = await index();
  // Every word must appear, the last as a prefix; a listed spelling as a phrase.
  const match = phrases.map((p) => {
    const w = p.split(" ").map((x) => `"${x}"`);
    return phrases.length > 1 ? `(${w.join(" + ")}${p.length > 4 ? " *" : ""})` : `(${w.join(" AND ")} *)`;
  }).join(" OR ");
  return (db.prepare("SELECT rowid AS id FROM q WHERE q MATCH ?").all(`{quote} : (${match})`) as { id: number }[])
    .map((h) => items.get(h.id)!)
    .sort((x, y) => x.date.localeCompare(y.date) || x.id - y.id);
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

/** At most `n` of a list, evenly along it: of each stretch the one that weighs most, the first of equals. */
function spread(list: Item[], n: number, weight: (i: Item) => number): Item[] {
  if (list.length <= n) return list;
  return Array.from({ length: n }, (_, i) => list
    .slice(Math.floor((i * list.length) / n), Math.floor(((i + 1) * list.length) / n))
    .reduce((best, x) => (weight(x) > weight(best) ? x : best)));
}

function byFigure(hits: Item[]): Item[][] {
  const m = new Map<string, Item[]>();
  for (const h of hits) m.set(h.figure, [...(m.get(h.figure) ?? []), h]);
  return [...m.values()].sort((a, b) => b.length - a.length || a[0].name.localeCompare(b[0].name, "id"));
}

/** Every topic of the wall, ready to move between without loading: the one spoken of last comes first. */
export async function deck(): Promise<Stage[]> {
  const topics = await Promise.all(WALL.map((w) => stage(w.q)));
  return topics.sort((a, b) => b.latest - a.latest || b.total - a.total);
}

/** Who talks about a topic, and how much in each month from the first to the last: everyone among the most heard of any month. */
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
  const inMonth = new Map<string, Item[]>();
  for (const h of hits) inMonth.set(h.month, [...(inMonth.get(h.month) ?? []), h]);
  const heard = new Set([...inMonth.values()].flatMap((l) => byFigure(l).slice(0, FACES).map((p) => p[0].figure)));
  const people = byFigure(hits).filter((p) => heard.has(p[0].figure));
  /** Short words from every month they spoke in; where there are none, the longer ones that still fit. */
  const passing = (p: Item[]) => [...new Set(p.map((i) => i.month))].flatMap((m) => {
    const said = p.filter((i) => i.month === m), upTo = (n: number) => said.filter((i) => i.quote.length <= n);
    return spread([PASSING, SHORT, LONGER].map(upTo).find((l) => l.length) ?? [], SAYS, (i) => Number(i.judged));
  });
  // An outlet's wrong date can lie ahead of today, which is no news.
  const today = Date.now();
  const latest = hits.reduce((t, i) => { const d = Date.parse(i.date); return d <= today && d > t ? d : t; }, 0);
  return {
    q: clean(q), label, latest, image: topicImage(phrases), total: hits.length, months, perMonth: perMonth(hits),
    faces: people.map((p) => ({
      id: p[0].figure, name: p[0].name, role: p[0].role, avatar: p[0].avatar, count: p.length, perMonth: perMonth(p),
      says: passing(p).map((i) => ({ id: i.id, text: i.quote, month: at.get(i.month)!, judged: i.judged })),
    })),
  };
}

/**
 * One person's words on a topic, a few at a time, oldest first: spread evenly
 * over when they spoke, and in each stretch the one most outlets carried
 * (of equals, one whose news has public reactions to show).
 * Only short ones, and those whole: a cut quote can say something else.
 */
export async function story(q: string, figure: string): Promise<Story | null> {
  const phrases = phrasesOf(q);
  const all = phrases.length ? (await hitsFor(phrases)).filter((i) => i.figure === figure) : [];
  if (!all.length) return null;
  const upTo = (n: number) => all.filter((i) => i.quote.length <= n);
  const from = [upTo(SHORT), upTo(LONGER), all].find((l) => l.length >= Math.min(3, all.length))!;
  const quotes = spread(from, SCENES, (i) => i.outlets.length + (i.judged ? 0.5 : 0));
  const { name, role, avatar } = all[0];
  return { id: figure, name, role, avatar, portrait: figureImage(figure, "portrait"), total: all.length, phrases, quotes };
}

const wordsOf = (s: string) => new Set(s.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) ?? []);
/** The same thing said twice, give or take a few words. */
function alike(a: string, b: string): boolean {
  const x = wordsOf(a), y = wordsOf(b);
  return [...x].filter((w) => y.has(w)).length > Math.min(x.size, y.size) * 0.6;
}

/** An event's own picture, unless it was renamed since: the file keeps the title it was drawn for. */
function sceneOf(i: Item): string | null {
  const drawn = wordsOf((PERISTIWA_IMAGES[i.event] ?? "").replace(/\.\w+$/, ""));
  return [...wordsOf(i.title)].some((w) => drawn.has(w)) ? peristiwaImage(i.event) : null;
}

/**
 * A topic as a comic, oldest page first. Each page is one stretch of time, and
 * its panels are words said as near each other as chance finds, by different
 * people where there are any: the same news best of all. They still weren't
 * answering each other, which the page must say.
 */
export async function comic(q: string, figures: string[], seed: number, most: number): Promise<ComicPage[]> {
  const phrases = phrasesOf(q);
  const hits = (phrases.length ? await hitsFor(phrases) : []).filter((i) => !figures.length || figures.includes(i.figure));
  const upTo = (n: number) => hits.filter((i) => i.quote.length <= n);
  // Everyone asked for should be in it, so longer words are let in for those with no short ones.
  const has = (l: Item[]) => l.length > 1 && figures.every((f) => l.some((i) => i.figure === f) || !hits.some((i) => i.figure === f));
  const pool = [upTo(PASSING), upTo(SHORT), upTo(LONGER)].find(has) ?? upTo(LONGER);
  if (!pool.length) return [];
  const roll = dice(seed), day = (i: Item) => new Date(i.date).getTime() / 86_400_000;
  const count = Math.min(COMIC_PAGES, Math.max(1, Math.floor(pool.length / Math.max(3, most))));
  return Array.from({ length: count }, (_, k) => {
    const stretch = pool.slice(Math.floor((k * pool.length) / count), Math.floor(((k + 1) * pool.length) / count));
    const panels = most - (most > 2 && roll() < 0.3 ? 1 : 0);
    let best: Item[] = [], least = Infinity;
    for (let t = 0; t < 24; t++) {
      const from = stretch[Math.floor(roll() * stretch.length)];
      const near = [...stretch].sort((a, b) => Math.abs(day(a) - day(from)) - Math.abs(day(b) - day(from)) || Number(b === from) - Number(a === from));
      const picked: Item[] = [];
      // One each, and more only where that leaves the page too empty.
      const enough = (round: number) => picked.length >= (round === 1 || figures.length ? panels : Math.min(3, panels));
      for (let round = 1; !enough(round) && round <= panels; round++) {
        for (const i of near) {
          if (enough(round)) break;
          if (!picked.some((p) => p.figure === i.figure && alike(p.quote, i.quote)) && picked.filter((p) => p.figure === i.figure).length < round) picked.push(i);
        }
      }
      const days = picked.map(day), events = new Set(picked.map((i) => i.event)).size;
      const people = new Set(picked.map((i) => i.figure)).size;
      const cost = (picked.length - people) * 1.5 + (Math.max(...days) - Math.min(...days)) / 30 - (picked.length - events) * 1.5 + roll()
        - picked.filter((i) => figureImage(i.figure, "portrait")).length * 0.4 - Number(picked.some(sceneOf)) - Number(picked.some((i) => i.judged)) * 0.5;
      if (cost < least) { least = cost; best = picked; }
    }
    // The first page opens on the topic itself, others on their news where it has a picture.
    const opening = k === 0 ? topicImage(phrases) : null;
    const pictured = opening ? null : best.find(sceneOf);
    if ((opening || pictured) && best.length >= most) best = best.filter((i) => i === pictured || i !== best[best.length - 1]).slice(0, most - 1);
    best.sort((a, b) => a.date.localeCompare(b.date) || a.id - b.id);
    return {
      turns: best.map(({ group: _group, ...i }) => ({
        ...i, portrait: figureImage(i.figure, "portrait"), face: ((FACE_AT as Record<string, number[]>)[i.figure] as [number, number, number]) ?? null,
      })),
      scene: opening ? { image: opening, title: null, before: 0 }
        : pictured ? { image: sceneOf(pictured)!, title: pictured.title, before: best.findIndex((i) => i.event === pictured.event) } : null,
    };
  });
}

/** A quote with its news: what happened, how the public reacted, and who reported it. */
export async function detail(id: number): Promise<Detail | null> {
  const item = (await index()).items.get(id);
  if (!item) return null;
  const { group: _group, event, ...quote } = item;
  const [about, counts, comments, sources] = await Promise.all([
    lqueryOne<{ name: string | null; summary: string | null; score: number | null; pct: number | null }>(
      `SELECT f.name, es.summary_text AS summary, b.anomaly_pct AS pct,
              (SELECT score FROM sentiment WHERE event_id = e.id
                ORDER BY (channel = 'youtube') DESC, sample_size DESC LIMIT 1) AS score
         FROM events e
         LEFT JOIN figures f ON f.id = e.figure_id
         LEFT JOIN event_summaries es ON es.event_id = e.id
         LEFT JOIN buzzer_signals b ON b.event_id = e.id
        WHERE e.id = ?`, [event]),
    lqueryOne<Record<"p" | "u" | "n" | "fp" | "fu" | "fn", number>>(
      `SELECT total(stance = 'positive') AS p, total(stance = 'neutral') AS u, total(stance = 'negative') AS n,
              total(figure_stance = 'positive') AS fp, total(figure_stance = 'neutral') AS fu, total(figure_stance = 'negative') AS fn
         FROM comments WHERE event_id = ?`, [event]),
    lquery<Detail["comments"][number]>(
      // Neutral on the news may still be praise or blame of the person in it.
      `SELECT text, COALESCE(NULLIF(stance, 'neutral'), figure_stance, 'neutral') AS stance, COALESCE(like_count, 0) AS likes FROM comments
        WHERE event_id = ? AND stance IS NOT NULL AND length(text) BETWEEN 12 AND 180
        ORDER BY like_count DESC, id LIMIT 3`, [event]),
    lquery<Detail["sources"][number]>(
      `SELECT source, url, title FROM articles WHERE event_id = ? AND url LIKE 'http%' ORDER BY published_at, id`, [event]),
  ]);
  const reaction = (positive: number, neutral: number, negative: number, score?: number | null): Reaction | null => {
    const total = positive + neutral + negative;
    return total < MIN_FIGURE_SAMPLE ? null
      : { positive, neutral, negative, total, score: toDisplayScore(score) ?? Math.round(((positive - negative) / total) * 100) };
  };
  const c = counts ?? { p: 0, u: 0, n: 0, fp: 0, fu: 0, fn: 0 };
  const toward = about?.name ? reaction(c.fp, c.fu, c.fn) : null;
  const { title, summary } = withoutTitleRepeats(item.title, about?.summary ?? null, about?.name ?? "");
  return {
    ...quote, title: title ?? item.title, reaction: reaction(c.p, c.u, c.n, about?.score), toward: toward && { ...toward, name: about!.name! },
    collected: c.p + c.u + c.n, coordinated: Math.round(about?.pct ?? 0), comments,
    summary: (summary ?? "").split("\n").map((l) => l.replace(/\s*\[Sumber[^\]]*\]/g, "").replace(/^\s*(?:[-*•–—]|\d+[.)])\s+/, "").trim()).filter(Boolean)
      .map((l) => l[0].toUpperCase() + l.slice(1)),
    sources: sources.filter((s, i) => sources.findIndex((x) => x.source === s.source) === i),
  };
}
