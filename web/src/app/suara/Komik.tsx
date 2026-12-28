"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { initials } from "@/lib/design";
import type { ComicPage, Turn } from "@/lib/suaraTypes";
import Layar, { type Origin } from "./Layar";
import { Paper } from "./Paper";
import { bounds, frame, inside, layout, room, stand, type Quad, type Room, type Shot } from "./panels";
import css from "./komik.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/** WIB, as the site's dates are. */
const local = (iso: string) => new Date(new Date(iso).getTime() + 7 * 3_600_000);

/** The narrator's box: when this was said, and how long after the panel before it. */
function caption(turn: Turn, before: Turn | undefined): string {
  const d = local(turn.date), date = `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  if (!before) return date;
  const days = Math.floor(d.getTime() / 86_400_000) - Math.floor(local(before.date).getTime() / 86_400_000);
  if (before.event === turn.event) return `Berita yang sama · ${date}`;
  if (days < 1) return `Hari yang sama · ${date}`;
  return `${days < 14 ? `${days} hari` : days < 60 ? `${Math.round(days / 7)} minggu` : `${Math.round(days / 30.4)} bulan`} kemudian · ${date}`;
}

type Panel = { kind: "scene"; image: string; title: string | null } | { kind: "turn"; turn: Turn; note: string; side: 1 | -1; ink: number };

function panelsOf(page: ComicPage): Panel[] {
  // Speakers take sides, as in any talk: whoever is drawn off-centre keeps theirs, others alternate.
  const sides = new Map<string, 1 | -1>();
  let next: 1 | -1 = -1;
  const plain = [...new Set(page.turns.filter((t) => !t.portrait).map((t) => t.figure))];
  const list = page.turns.map((turn, i): Panel => {
    if (!sides.has(turn.figure)) {
      const u = turn.face?.[0] ?? 0.5;
      sides.set(turn.figure, u < 0.42 ? -1 : u > 0.58 ? 1 : next);
    }
    const side = sides.get(turn.figure)!;
    next = side === 1 ? -1 : 1;
    return { kind: "turn", turn, note: caption(turn, page.turns[i - 1]), side, ink: page.turns[0].id + plain.indexOf(turn.figure) };
  });
  if (page.scene) list.splice(page.scene.before, 0, { kind: "scene", image: page.scene.image, title: page.scene.title });
  return list;
}

/** Pages are portrait: two to an opened book where there's room, one on a phone. */
function shape({ w, h }: { w: number; h: number }) {
  const spread = w >= 860 && h >= 480 && w > h * 1.15, low = !spread && w > h;
  const page = { w: Math.floor(spread ? Math.min(w / 2, h * 0.74) : low ? w : Math.min(w, h * 0.8)), h };
  return { spread, page, most: low ? 2 : h >= 860 && page.w >= 600 ? 4 : h >= 710 && page.w >= 500 ? 3 : 2 };
}

const sizeOf = (p: ComicPage | undefined) => (p ? p.turns.length + (p.scene ? 1 : 0) : 0);

/** A topic read as a comic book, each panel coloured in as its person speaks. */
export default function Komik({ q, label, ids, seed, origin, held, onDetail, onShuffle, onClose }: {
  q: string; label: string; ids: string[]; seed: number; origin: Origin | null; held: boolean; onDetail: (quote: number) => void; onShuffle: () => void; onClose: () => void;
}) {
  const [book, setBook] = useState<{ seed: number; pages: ComicPage[] | null } | null>(null);
  /** The page read, the left one of two; and the one being turned from. */
  const [at, setAt] = useState(0);
  const [from, setFrom] = useState<number | null>(null);
  const [said, setSaid] = useState(1);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const sheet = useRef<HTMLDivElement>(null);
  const tokoh = ids.join(",");
  const { spread, page, most } = shape(size), ready = size.w > 0, per = spread ? 2 : 1;

  useEffect(() => {
    if (!ready) return;
    let live = true;
    fetch(`/suara/komik?${new URLSearchParams({ q, tokoh, acak: String(seed), isi: String(most) })}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((pages: ComicPage[] | null) => { if (live) { setBook({ seed, pages }); setAt(0); setFrom(null); setSaid(calm() ? Infinity : 1); } });
    return () => { live = false; };
  }, [q, tokoh, seed, ready, most]);
  useEffect(() => {
    const el = sheet.current!;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    measure();
    return () => watch.disconnect();
  }, []);

  const pages = book?.pages, count = pages?.length ?? 0;
  const left = at - (at % per), openings = Math.ceil(count / per);
  const shown = pages?.slice(left, left + per) ?? [];
  const total = shown.reduce((n, p) => n + sizeOf(p), 0);

  const turn = (by: 1 | -1) => {
    const to = left + by * per;
    if (to < 0 || to >= count) return;
    setFrom(calm() ? null : left);
    setAt(to);
    // A page gone back to has been read.
    setSaid(by < 0 || calm() ? Infinity : 1);
  };
  const on = () => (said < total ? setSaid(said + 1) : turn(1));

  // They speak in turn, each given the time their words take to read.
  useEffect(() => {
    if (held || from !== null || said >= total) return;
    const panels = (pages ?? []).slice(left, left + per).flatMap(panelsOf), now = panels[said - 1];
    const t = setTimeout(() => setSaid((n) => n + 1), now.kind === "scene" ? 1700 : 1000 + now.turn.quote.length * 34);
    return () => clearTimeout(t);
  }, [held, from, pages, left, per, said, total]);
  useEffect(() => {
    if (held) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") on();
      if (e.key === "ArrowLeft") turn(-1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });
  // The next pages' pictures, before they're turned to.
  useEffect(() => {
    for (const next of pages?.slice(left + per, left + per * 2) ?? []) {
      for (const src of [next.scene?.image, ...next.turns.map((t) => t.portrait)]) if (src) new Image().src = src;
    }
  }, [pages, left, per]);

  /** A page by its number, with so many of its panels spoken. */
  const leaf = (n: number, spoken: number) => (
    <Page key={`${book!.seed} ${n}`} page={pages?.[n]} seed={book!.seed * 31 + n} label={n === 0 ? label : null} size={page} said={spoken}
      hand={!spread ? "only" : n % 2 ? "right" : "left"} last={n >= count} onDetail={onDetail} />
  );
  // The first to speak waits for the page to land; what has been read is there at once.
  const now = (n: number) => (from !== null && said < Infinity ? 0 : n === left ? said : said - sizeOf(pages?.[left]));
  // While a leaf turns, one side of the book is still the old opening's and the other already the new one's.
  const ahead = from !== null && from < left, old = from ?? left;
  const press = useRef<{ x: number } | null>(null);
  return (
    <Layar label={`Komik: ${label}`} origin={origin} onClose={onClose} className={`${css.book} ${spread ? css.open : ""}`}>
      <div className={css.head}>
        <p><span>Apa kata mereka soal </span><b>{label}</b></p>
        <button type="button" className={css.shuffle} onClick={onShuffle}>Acak lagi</button>
      </div>
      <div
        ref={sheet} className={css.sheet}
        onPointerDown={(e) => { press.current = (e.target as Element).closest("button") ? null : { x: e.clientX }; }}
        onPointerUp={(e) => {
          const p = press.current, r = e.currentTarget.getBoundingClientRect();
          press.current = null;
          if (!p) return;
          const by = e.clientX - p.x, edge = (r.width - page.w * per) / 2 + page.w * 0.14;
          if (Math.abs(by) > 45) turn(by < 0 ? 1 : -1);
          else if (e.clientX - r.left < edge) turn(-1);
          else on();
        }}
        onPointerCancel={() => { press.current = null; }}
      >
        {book && !count ? <p className={css.none}>{pages ? "Belum ada ucapan yang cukup pendek untuk komik." : "Komik gagal dimuat. Coba lagi."}</p> : null}
        {book && count ? (
          <div key={book.seed} className={css.pages} style={{ width: page.w * per, height: page.h }}>
            {spread ? (
              <>
                <div className={css.side}>{ahead ? leaf(old, Infinity) : leaf(left, now(left))}</div>
                <div className={css.side} data-right>{from !== null && !ahead ? leaf(old + 1, Infinity) : leaf(left + 1, now(left + 1))}</div>
              </>
            ) : <div className={css.side}>{from !== null && !ahead ? leaf(old, Infinity) : leaf(left, now(left))}</div>}
            {from !== null ? (
              <div key={`${from} ${left}`} className={css.leaf} data-back={!ahead || undefined} style={{ width: page.w, left: spread ? page.w : 0 }}
                onAnimationEnd={(e) => { if (e.target === e.currentTarget) setFrom(null); }}>
                <div>{ahead ? leaf(old + per - 1, Infinity) : leaf(left + per - 1, Infinity)}</div>
                <div>{spread ? (ahead ? leaf(left, now(left)) : leaf(old, Infinity)) : <div className={css.page} style={{ width: page.w, height: page.h }} />}</div>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className={css.foot}>
        <p>Diucapkan terpisah lalu disusun menurut tanggal, <b>bukan percakapan langsung</b>. Ilustrasi, bukan foto.</p>
        <button type="button" aria-label="Halaman sebelumnya" disabled={left === 0} onClick={() => turn(-1)}>←</button>
        <span aria-live="polite">{count ? `${left / per + 1} / ${openings}` : ""}</span>
        <button type="button" aria-label="Halaman berikutnya" disabled={left + per >= count} data-ready={(said >= total && from === null) || undefined} onClick={() => turn(1)}>→</button>
      </div>
    </Layar>
  );
}

/** One portrait page. Past the end of the comic, a blank one. */
function Page({ page, seed, label, size, said, hand, last, onDetail }: {
  page: ComicPage | undefined; seed: number; label: string | null; size: { w: number; h: number }; said: number; hand: "left" | "right" | "only"; last: boolean; onDetail: (quote: number) => void;
}) {
  const margin = hand === "only" ? 0 : 14;
  const panels = useMemo(() => (page ? panelsOf(page) : []), [page]);
  const quads = useMemo(() => layout(panels.map((p) => (p.kind === "turn" ? p.turn.quote.length : 0)), size.w - margin * 2, size.h - margin * 2, seed), [panels, size.w, size.h, margin, seed]);
  return (
    <div className={css.page} data-hand={hand} data-read={said === Infinity || undefined} style={{ width: size.w, height: size.h, padding: margin }}>
      {last ? <p className={css.end}>Tamat</p> : (
        <div className={css.panels}>
          {panels.map((panel, i) => <PanelView key={i} quad={quads[i]} panel={panel} label={label} on={i < said} onDetail={onDetail} />)}
        </div>
      )}
    </div>
  );
}

function PanelView({ quad, panel, label, on, onDetail }: { quad: Quad; panel: Panel; label: string | null; on: boolean; onDetail: (quote: number) => void }) {
  const box = bounds(quad), points = quad.map(([x, y]) => [x - box.x, y - box.y]);
  const cut = `polygon(${points.map(([x, y]) => `${x.toFixed(1)}px ${y.toFixed(1)}px`).join(",")})`;
  const safe = inside(quad, 12);
  // The words keep clear of the narrator's box, and of the face: if they can't, the camera steps back.
  const words = { ...safe, y: safe.y + 32, h: safe.h - 32 }, most = safe.w > 420 ? 18 : 16;
  let shot: Shot | null = null, place: Room | null = null;
  if (panel.kind === "turn") {
    const { portrait, face, quote } = panel.turn;
    shot = portrait ? frame(box, face ?? [0.5, 0.25, 0.4], panel.side) : stand(box, panel.side);
    place = room(words, shot.face, quote, most);
    if (portrait && (place.over || place.font < 13)) {
      const far = frame(box, face ?? [0.5, 0.25, 0.4], panel.side, true), there = room(words, far.face, quote, most);
      if (place.over ? !there.over : there.font > place.font && !there.over) { shot = far; place = there; }
    }
  }
  const [light, dark] = INKS[panel.kind === "turn" ? panel.ink % INKS.length : 0];
  return (
    <section className={css.panel} data-on={on || undefined} style={{ left: box.x, top: box.y, width: box.w, height: box.h }} aria-label={panel.kind === "turn" ? panel.turn.name : undefined} aria-hidden={!on}>
      <div className={css.picture} data-plain={(panel.kind === "turn" && !panel.turn.portrait) || undefined} style={{ clipPath: cut, "--light": light, "--dark": dark } as React.CSSProperties}>
        {panel.kind === "scene" ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={panel.image} alt="" draggable={false} className={css.view} />
        ) : (
          <div data-fades={shot!.fades} className={css.shot} style={{ width: shot!.width, height: shot!.height, left: shot!.x, top: shot!.y, transformOrigin: `${shot!.face.x - shot!.x}px ${shot!.face.y - shot!.y}px` }}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {panel.turn.portrait ? <img src={panel.turn.portrait} alt="" draggable={false} /> : <Shadow name={panel.turn.name} />}
          </div>
        )}
      </div>
      <svg aria-hidden className={css.frame} width={box.w} height={box.h}><polygon points={points.map((p) => p.join()).join(" ")} /></svg>
      {panel.kind === "scene" ? (
        label && !panel.title ? <h2 className={css.cover} style={{ left: safe.x, bottom: box.h - safe.y - safe.h, width: safe.w }}><span>Apa kata mereka soal</span> {label}</h2>
          : <p className={css.news} style={{ left: safe.x, top: safe.y, maxWidth: safe.w }}>{panel.title}</p>
      ) : (
        <>
          <p className={css.note} style={{ left: safe.x, top: safe.y, maxWidth: safe.w }}>{panel.note}</p>
          {on ? <Bubble turn={panel.turn} room={place!} face={shot!.face} onDetail={onDetail} /> : null}
        </>
      )}
    </section>
  );
}

/** The words, beside the face that says them. */
function Bubble({ turn, room: r, face, onDetail }: { turn: Turn; room: Room; face: { x: number; y: number; r: number }; onDetail: (quote: number) => void }) {
  const el = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const b = el.current!, { box, side } = r, flat = side === "left" || side === "right";
    let font = r.font, width = r.width;
    const fit = () => { b.style.fontSize = `${font}px`; b.style.width = "max-content"; b.style.maxWidth = `${width}px`; };
    fit();
    while (b.offsetHeight > box.h && (font > 11 || width < box.w)) {
      if (width < box.w) width = Math.min(box.w, width + 30); else font -= 0.5;
      fit();
    }
    const w = b.offsetWidth, h = b.offsetHeight;
    const within = (v: number, from: number, size: number, own: number) => Math.max(from, Math.min(from + size - own, v));
    const x = side === "right" ? box.x : side === "left" ? box.x + box.w - w : within(face.x - w / 2, box.x, box.w, w);
    const y = r.over ? box.y + box.h - h : side === "below" ? box.y : side === "above" ? box.y + box.h - h : within(face.y - h * 0.45, box.y, box.h, h);
    b.style.left = `${x}px`;
    b.style.top = `${y}px`;
    // The tail's tip hangs 19px off its middle; aimed at the mouth, a little under the face's middle.
    b.style.setProperty("--tail", `${Math.min(w - 34, Math.max(34, face.x - x + 19))}px`);
    b.style.setProperty("--tail-y", `${Math.min(h - 28, Math.max(28, face.y + face.r * 0.25 - y + (side === "right" ? 19 : -19)))}px`);
  });
  return (
    <button ref={el} type="button" className={css.bubble} data-place={r.side} onClick={() => onDetail(turn.id)}>
      <Paper tail="down" />
      <b>{turn.name}</b>
      {turn.quote}
      <em>{turn.judged ? "Reaksi publik" : "Lihat detail"} →</em>
    </button>
  );
}

const INKS = [["#c1563f", "#7c2417"], ["#3d6a8f", "#1d3557"], ["#7d8f4e", "#414f22"], ["#c9973a", "#7b5414"]];

/** Someone with no portrait: a cut-out figure and their initials. */
function Shadow({ name }: { name: string }) {
  return (
    <svg aria-hidden viewBox="0 0 640 853">
      <path d="M320 178c62 0 98 46 96 112-2 58-24 104-52 124v44c84 18 168 48 192 118 16 50 22 160 24 277H60c2-117 8-227 24-277 24-70 108-100 192-118v-44c-28-20-50-66-52-124-2-66 34-112 96-112z" />
      <text x="320" y="326" textAnchor="middle" fontSize="92" fontWeight="900" letterSpacing="-4">{initials(name)}</text>
    </svg>
  );
}
