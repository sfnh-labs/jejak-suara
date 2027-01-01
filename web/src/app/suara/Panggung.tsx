"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { LogoMark } from "@/components/LogoMark";
import { LINKS } from "@/components/Nav";
import { firstName, initials } from "@/lib/design";
import type { Face, Stage } from "@/lib/suaraTypes";
import Catatan from "./Catatan";
import Cerita from "./Cerita";
import Komik from "./Komik";
import type { Origin } from "./Layar";
import { Paper, PaperFilters } from "./Paper";
import { radii, useCrowd } from "./useCrowd";
import Waktu, { monthName } from "./Waktu";
import css from "./panggung.module.css";

/** Until someone touches it, the stage moves on by itself. */
const TOUR_MS = 11_000;
/** The breath between one person's words and the next's. How long they stay up is `talk` in the CSS. */
const BREATH_MS = 900;
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * "Apa kata mereka soal …?": one full-screen scene, no pages. Topics are
 * swiped between, and the faces stay, swimming to their new places and sizes.
 */
export default function Panggung({ initial }: { initial: Stage[] }) {
  const params = useSearchParams();
  const [topics, setTopics] = useState(initial);
  const q = params.get("q"), tokoh = params.get("tokoh"), detail = Number(params.get("ucapan")) || null;
  const open = useMemo(() => (tokoh ?? "").split(",").filter(Boolean).slice(0, 4), [tokoh]);
  // The comic's seed, so a link opens on the same pages.
  const comic = Number(params.get("komik")) || (open.length > 1 ? 1 : null);
  const away = open.length > 0 || comic !== null || detail !== null;
  const asked = topics.findIndex((t) => t.q.toLowerCase() === q?.toLowerCase());
  const [tour, setTour] = useState(0);
  const [touring, setTouring] = useState(asked < 0);
  const at = asked >= 0 ? asked : tour;
  const topic = topics[at];
  const [side, setSide] = useState<1 | -1>(1);

  const last = topic.months.length - 1;
  const [now, setNow] = useState(last);
  const [playing, setPlaying] = useState(false);
  const [leaving, setLeaving] = useState<Face[]>([]);
  const [talk, setTalk] = useState<({ face: Face } & Face["says"][number]) | null>(null);
  const [origin, setOrigin] = useState<Origin | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [finding, setFinding] = useState(false);
  const [menu, setMenu] = useState(false);
  const [notice, setNotice] = useState("");
  const [size, setSize] = useState({ w: 0, h: 0 });

  const root = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const crowd = useCrowd(box, away, useCallback((id: string) => setLeaving((l) => l.filter((f) => f.id !== id)), []));

  const phone = size.w > 0 && size.w < 600;
  const faces = useMemo(() => topic.faces.slice(0, phone ? 11 : undefined), [topic, phone]);
  const soFar = useMemo(() => faces.map((f) => f.perMonth.slice(0, now + 1).reduce((a, b) => a + b, 0)), [faces, now]);

  // ------------------------------------------------------------- moving about

  const setUrl = useCallback((next: { q: string; tokoh?: string; komik?: string; ucapan?: string }, push: boolean) => {
    const url = `/?${new URLSearchParams(next as Record<string, string>)}`;
    window.history[push ? "pushState" : "replaceState"](null, "", url);
  }, []);
  const go = useCallback((to: number) => {
    const n = (to + topics.length) % topics.length;
    setTouring(false);
    if (n === at) return;
    setSide(to > at ? 1 : -1);
    setUrl({ q: topics[n].q }, true);
  }, [at, topics, setUrl]);

  useEffect(() => {
    if (!touring || away || calm()) return;
    const t = setTimeout(() => { setSide(1); setTour((i) => (i + 1) % topics.length); }, TOUR_MS);
    return () => clearTimeout(t);
  }, [touring, tour, away, topics.length]);

  // A topic plays its months as it comes on: the faces grow as they speak.
  const shown = useRef<Stage | null>(null);
  useLayoutEffect(() => {
    if (shown.current === topic) return;
    const old = shown.current;
    shown.current = topic;
    if (old) {
      const stay = new Set(topic.faces.map((f) => f.id));
      setLeaving((l) => [...l, ...old.faces.filter((f) => !l.some((x) => x.id === f.id))].filter((f) => !stay.has(f.id)));
    }
    setTalk(null);
    setNow(calm() ? last : 0);
    setPlaying(!calm());
  }, [topic, last]);
  useEffect(() => {
    if (!playing) return;
    if (now >= last) { setPlaying(false); return; }
    const t = setTimeout(() => setNow((n) => Math.min(last, n + 1)), Math.min(220, Math.max(70, 4200 / (last + 1))));
    return () => clearTimeout(t);
  }, [playing, now, last]);

  useEffect(() => {
    const el = box.current!;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    measure();
    return () => watch.disconnect();
  }, []);
  const { cast, spot, speak } = crowd;
  useEffect(() => { speak(talk?.face.id ?? null); }, [talk, speak]);
  useEffect(() => {
    if (!size.w) return;
    const full = radii(faces.map((f) => f.count), size.w, size.h);
    cast(new Map(faces.map((f, i) => [f.id, soFar[i] ? full[i] * Math.max(0.3, Math.sqrt(soFar[i] / f.count)) : 0])), side);
  }, [faces, soFar, size, side, cast]);

  useEffect(() => {
    const s = strip.current, a = s?.querySelector<HTMLElement>("[aria-current]");
    if (s && a) s.scrollTo({ left: a.offsetLeft - s.clientWidth / 2 + a.offsetWidth / 2, behavior: calm() ? "auto" : "smooth" });
  }, [at]);

  // ------------------------------------------------ what they say in passing

  const turn = useRef(Math.floor(Math.random() * 100));
  const heard = useRef(new Set<number>());
  const quiet = away || playing || dragging;
  useEffect(() => {
    if (quiet || talk) return;
    const say = () => {
      // Nothing said after the line. Held at a month, what was said nearest before it.
      const can = faces.filter((f) => f.says.some((s) => s.month <= now) && (spot(f.id)?.r ?? 0) > 20);
      if (!can.length) return;
      if (now < last) {
        const latest = (f: Face) => f.says.reduce((m, s) => (s.month <= now ? Math.max(m, s.month) : m), -1);
        can.sort((a, b) => latest(b) - latest(a)).splice(4);
      }
      // The few with public reactions to show go first, once each.
      for (const face of can) {
        const s = face.says.find((x) => x.judged && x.month <= now && !heard.current.has(x.id));
        if (s) { heard.current.add(s.id); return setTalk({ face, ...s }); }
      }
      const i = turn.current++, f = can[i % can.length], said = f.says.filter((s) => s.month <= now);
      setTalk({ face: f, ...(now < last ? said[said.length - 1] : said[i % said.length]) });
    };
    const t = setInterval(say, BREATH_MS);
    return () => clearInterval(t);
  }, [faces, quiet, talk, spot, now, last]);
  useEffect(() => () => setTalk(null), [faces, quiet, now]);
  /** What is open now, under a quote's record. */
  const here = { q: topic.q, ...(tokoh ? { tokoh } : {}), ...(comic ? { komik: String(comic) } : {}) };
  const look = (id: number) => {
    setTouring(false);
    setUrl({ ...here, ucapan: String(id) }, true);
  };
  const seed = () => String(1 + Math.floor(Math.random() * 99_998));

  // ----------------------------------------------------- wheel, swipe and keys

  const wheeled = useRef(0);
  useEffect(() => {
    if (away) return;
    const el = root.current!;
    const wheel = (e: WheelEvent) => {
      if ((e.target as Element).closest("[data-strip]")) return;
      e.preventDefault();
      const by = Math.abs(e.deltaY) > Math.abs(e.deltaX) ? e.deltaY : e.deltaX;
      if (Math.abs(by) < 12 || e.timeStamp - wheeled.current < 750) return;
      wheeled.current = e.timeStamp;
      go(at + Math.sign(by));
    };
    const key = (e: KeyboardEvent) => {
      if ((e.target as Element).closest("input")) return;
      const by = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
      if (by) { e.preventDefault(); go(at + by); }
    };
    el.addEventListener("wheel", wheel, { passive: false });
    window.addEventListener("keydown", key);
    return () => { el.removeEventListener("wheel", wheel); window.removeEventListener("keydown", key); };
  }, [away, go, at]);

  const swipe = useRef<{ x: number; y: number } | null>(null);

  // ---------------------------------------------------------------- the faces

  const grab = useRef<{ id: string; x: number; y: number; dx: number; dy: number; moved: boolean } | null>(null);
  const inBox = (e: { clientX: number; clientY: number }) => {
    const r = box.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const show = (ids: string[]) => {
    const s = spot(ids[ids.length - 1]), r = box.current!.getBoundingClientRect();
    setOrigin(s ? { x: r.left + s.x, y: r.top + s.y, r: s.r } : null);
    setTouring(false);
    setUrl({ q: topic.q, tokoh: ids.join(","), ...(ids.length > 1 ? { komik: seed() } : {}) }, true);
  };

  const find = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const words = String(new FormData(e.currentTarget).get("q") ?? "").trim();
    if (words.length < 2) return;
    const known = topics.findIndex((t) => [t.q, t.label].some((x) => x.toLowerCase() === words.toLowerCase()));
    if (known >= 0) { setFinding(false); return go(known); }
    const r = await fetch(`/suara/panggung?${new URLSearchParams({ q: words })}`).catch(() => null);
    const found = r?.ok ? ((await r.json()) as Stage) : null;
    if (!found?.total) {
      setNotice(found ? `Belum ada yang tercatat bicara soal “${words}”` : "Pencarian gagal. Coba lagi.");
      setTimeout(() => setNotice(""), 3500);
      return;
    }
    setTouring(false);
    setFinding(false);
    setSide(1);
    setTopics((t) => [found, ...t]);
    setUrl({ q: found.q }, true);
  };

  const all = [...faces.map((f, i) => ({ f, n: soFar[i], out: false })), ...leaving.filter((l) => !faces.some((f) => f.id === l.id)).map((f) => ({ f, n: 0, out: true }))];

  return (
    <div
      ref={root} className={css.root}
      onPointerDown={() => setTouring(false)}
      onPointerMove={(e) => {
        if (e.pointerType !== "mouse") return;
        root.current!.style.setProperty("--px", String(e.clientX / window.innerWidth - 0.5));
        root.current!.style.setProperty("--py", String(e.clientY / window.innerHeight - 0.5));
      }}
    >
      <PaperFilters />
      <Backdrop src={topic.image} />

      <header className={css.top}>
        <Link href="/" className={css.logo} aria-label="Jejak Suara, beranda"><LogoMark height={34} tier="L" color="currentColor" /><b>Jejak Suara</b></Link>
        <nav aria-label="Utama" className={css.menu} data-open={menu || undefined} data-finding={finding || undefined} onKeyDown={(e) => { if (e.key === "Escape") setMenu(false); }}>
          <button type="button" className={css.round} aria-label={menu ? "Tutup menu" : "Menu"} aria-expanded={menu} onClick={() => { setMenu((v) => !v); setFinding(false); }}>
            <svg aria-hidden viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
              <path d={menu ? "M5 5l14 14M19 5L5 19" : "M4 7h16M4 12h16M4 17h16"} />
            </svg>
          </button>
          <div className={css.links}>
            {menu ? <Paper /> : null}
            {LINKS.filter((l) => l.href !== "/").map((l) => <Link key={l.href} href={l.href}>{l.label}</Link>)}
          </div>
        </nav>
        {finding ? (
          <form role="search" className={css.search} onSubmit={find}>
            <input name="q" type="search" aria-label="Topik" placeholder="Topik apa?" autoFocus onKeyDown={(e) => { if (e.key === "Escape") setFinding(false); }} />
          </form>
        ) : null}
        <button type="button" className={css.round} aria-label={finding ? "Tutup pencarian" : "Cari topik"} onClick={() => { setFinding((v) => !v); setMenu(false); }}>
          <svg aria-hidden viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
            {finding ? <path d="M5 5l14 14M19 5L5 19" /> : <><circle cx="10.5" cy="10.5" r="6.5" /><path d="M15.5 15.5L21 21" /></>}
          </svg>
        </button>
      </header>

      <h1 className={css.title}>
        <span>Apa kata mereka soal</span>{" "}
        <b key={topic.q} data-long={topic.label.length > 11 || undefined} aria-label={topic.label}>
          {[...topic.label].map((c, i) => <i key={i} aria-hidden style={{ animationDelay: `${i * 28}ms` }}>{c === " " ? "\u00a0" : c}</i>)}
        </b>
      </h1>
      <button type="button" className={css.read} onClick={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        setOrigin({ x: r.left + r.width / 2, y: r.top + r.height / 2, r: 0 });
        setTouring(false);
        setUrl({ q: topic.q, komik: seed() }, true);
      }}>
        <Paper />
        <svg aria-hidden viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round"><path d="M3 3h18v18H3zM3 13l18-3M13 3l-2 8.5M9 12l2 9" /></svg>
        Baca komiknya
      </button>

      <div
        ref={box} className={css.crowd} data-dragging={dragging || undefined} data-talking={talk ? true : undefined}
        onPointerDown={(e) => { swipe.current = e.target === e.currentTarget ? { x: e.clientX, y: e.clientY } : null; }}
        onPointerUp={(e) => {
          const s = swipe.current;
          swipe.current = null;
          if (!s) return;
          const dx = e.clientX - s.x, dy = e.clientY - s.y;
          if (Math.max(Math.abs(dx), Math.abs(dy)) > 50) go(at + ((Math.abs(dx) > Math.abs(dy) ? dx : dy) < 0 ? 1 : -1));
        }}
      >
        {all.map(({ f, n, out }) => (
          <button
            key={f.id} ref={crowd.face(f.id)} type="button" className={css.face} data-out={out || undefined} data-speaking={talk?.face.id === f.id || undefined}
            data-target={target === f.id || undefined} tabIndex={n ? 0 : -1} aria-label={`${f.name}, ${n} ucapan`}
            onPointerDown={(e) => {
              const s = spot(f.id), p = inBox(e);
              if (!s || out) return;
              e.currentTarget.setPointerCapture(e.pointerId);
              grab.current = { id: f.id, x: e.clientX, y: e.clientY, dx: s.x - p.x, dy: s.y - p.y, moved: false };
            }}
            onPointerMove={(e) => {
              const g = grab.current;
              if (!g || g.id !== f.id) return;
              if (!g.moved && Math.hypot(e.clientX - g.x, e.clientY - g.y) < 8) return;
              if (!g.moved) { g.moved = true; crowd.hold(f.id); setDragging(true); }
              const p = inBox(e);
              crowd.drag(f.id, p.x + g.dx, p.y + g.dy);
              setTarget(crowd.under(f.id));
            }}
            onPointerUp={() => {
              const on = grab.current?.moved ? crowd.under(f.id) : null;
              crowd.hold(null);
              setDragging(false);
              setTarget(null);
              if (on) show([on, f.id]);
            }}
            onPointerCancel={() => { grab.current = null; crowd.hold(null); setDragging(false); setTarget(null); }}
            onClick={() => { const moved = grab.current?.moved; grab.current = null; if (!moved && !out) show([f.id]); }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {f.avatar ? <img src={f.avatar} alt="" draggable={false} /> : <span className={css.initials}>{initials(f.name)}</span>}
            <span className={css.name}>{f.name.length <= 10 ? f.name : firstName(f.name)}</span>
          </button>
        ))}
        {talk ? (
          <div key={talk.id} ref={crowd.follower(talk.face.id)} className={css.talk}>
            {/* It leaves when its animation ends, which hovering or focusing it holds. */}
            <button type="button" onClick={() => look(talk.id)} onAnimationEnd={(e) => { if (e.target === e.currentTarget) setTalk(null); }}>
              <Paper tail="down" />
              <b>{talk.face.name} <i>{monthName(topic.months[talk.month])}</i></b>
              {talk.text}
              <em>{talk.judged ? "Reaksi publik" : "Lihat detail"} →</em>
            </button>
          </div>
        ) : null}
        <p className={css.hint} aria-live="polite">{notice || (dragging ? (target ? "Lepas untuk komik berdua" : "Seret ke wajah lain") : "")}</p>
      </div>

      <Waktu key={`waktu ${topic.q}`} stage={topic} now={Math.min(now, last)} talk={talk} onPick={(i) => { setPlaying(false); setNow(i); }} />

      <div ref={strip} className={css.strip} data-strip role="group" aria-label="Topik">
        {topics.map((t, i) => (
          <button key={t.q} type="button" aria-current={i === at ? "true" : undefined} onClick={() => go(i)}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {t.image ? <img src={t.image} alt="" draggable={false} /> : null}
            <span>{t.label}</span>
          </button>
        ))}
      </div>
      <p className={css.small}>
        Makin besar wajahnya, makin sering bicara. Ilustrasi, bukan foto.{" "}
        <b>{topic.total.toLocaleString("id-ID")} ucapan</b>
      </p>

      {comic ? (
        <Komik key={`komik ${topic.q} ${open.join()}`} q={topic.q} label={topic.label} ids={open} seed={comic} origin={origin} held={detail !== null} onDetail={look}
          onShuffle={() => setUrl({ ...here, komik: seed() }, false)} onClose={() => setUrl({ q: topic.q }, false)} />
      ) : open.length ? (
        <Cerita key={`cerita ${topic.q}`} q={topic.q} id={open[0]} origin={origin} held={detail !== null} onDetail={look} onClose={() => setUrl({ q: topic.q }, false)} />
      ) : null}
      {detail ? <Catatan key={`catatan ${detail}`} id={detail} onClose={() => setUrl(here, false)} /> : null}
    </div>
  );
}

/** The topic's illustration behind everything, the next one fading in over the last. */
function Backdrop({ src }: { src: string | null }) {
  const [layers, setLayers] = useState<{ src: string | null; n: number }[]>([{ src, n: 0 }]);
  const top = layers[layers.length - 1];
  if (top.src !== src) setLayers([top, { src, n: top.n + 1 }]);
  return (
    <div className={css.back} aria-hidden>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {layers.map((l) => <div key={l.n} className={css.layer}>{l.src ? <img src={l.src} alt="" /> : null}</div>)}
    </div>
  );
}
