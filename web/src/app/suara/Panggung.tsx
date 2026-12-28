"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { LogoMark } from "@/components/LogoMark";
import { firstName, initials } from "@/lib/design";
import type { Face, Stage } from "@/lib/suaraTypes";
import Cerita, { type Origin } from "./Cerita";
import { Paper, PaperFilters } from "./Paper";
import { radii, useCrowd } from "./useCrowd";
import css from "./panggung.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const monthName = (m: string) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;
/** Until someone touches it, the stage moves on by itself. */
const TOUR_MS = 10_000;
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * "Apa kata mereka soal …?": one full-screen scene, no pages. Topics are
 * swiped between, and the faces stay, swimming to their new places and sizes.
 */
export default function Panggung({ initial }: { initial: Stage[] }) {
  const params = useSearchParams();
  const [topics, setTopics] = useState(initial);
  const q = params.get("q"), tokoh = params.get("tokoh");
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
  const [talk, setTalk] = useState<{ id: string; text: string } | null>(null);
  const [origin, setOrigin] = useState<Origin | null>(null);
  const [target, setTarget] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [finding, setFinding] = useState(false);
  const [notice, setNotice] = useState("");
  const [size, setSize] = useState({ w: 0, h: 0 });

  const root = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const open = useMemo(() => (tokoh ?? "").split(",").filter(Boolean).slice(0, 2), [tokoh]);
  const crowd = useCrowd(box, open.length > 0, useCallback((id: string) => setLeaving((l) => l.filter((f) => f.id !== id)), []));

  const phone = size.w > 0 && size.w < 600;
  const faces = useMemo(() => topic.faces.slice(0, phone ? 11 : undefined), [topic, phone]);
  const soFar = useMemo(() => faces.map((f) => f.perMonth.slice(0, now + 1).reduce((a, b) => a + b, 0)), [faces, now]);

  // ------------------------------------------------------------- moving about

  const setUrl = useCallback((next: { q: string; tokoh?: string }, push: boolean) => {
    const url = `/suara?${new URLSearchParams(next as Record<string, string>)}`;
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
    if (!touring || open.length || calm()) return;
    const t = setTimeout(() => { setSide(1); setTour((i) => (i + 1) % topics.length); }, TOUR_MS);
    return () => clearTimeout(t);
  }, [touring, tour, open.length, topics.length]);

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
  const { cast, spot } = crowd;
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

  useEffect(() => {
    if (open.length || playing || dragging) return;
    let i = Math.floor(Math.random() * 100);
    const say = () => {
      const can = faces.filter((f) => f.says.length && (spot(f.id)?.r ?? 0) > 20);
      if (!can.length) return;
      const f = can[i++ % can.length];
      setTalk({ id: f.id, text: f.says[i % f.says.length] });
    };
    const first = setTimeout(say, 500);
    const every = calm() ? undefined : setInterval(say, 4200);
    return () => { clearTimeout(first); clearInterval(every); setTalk(null); };
  }, [faces, open.length, playing, dragging, spot]);

  // ----------------------------------------------------- wheel, swipe and keys

  const wheeled = useRef(0);
  useEffect(() => {
    if (open.length) return;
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
  }, [open.length, go, at]);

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
    setUrl({ q: topic.q, tokoh: ids.join(",") }, true);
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

  const peak = Math.max(...topic.perMonth, 1);
  const all = [...faces.map((f, i) => ({ f, n: soFar[i], out: false })), ...leaving.map((f) => ({ f, n: 0, out: true }))];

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
        {finding ? (
          <form role="search" className={css.search} onSubmit={find}>
            <input name="q" type="search" aria-label="Topik" placeholder="Topik apa?" autoFocus onKeyDown={(e) => { if (e.key === "Escape") setFinding(false); }} />
          </form>
        ) : null}
        <button type="button" className={css.round} aria-label={finding ? "Tutup pencarian" : "Cari topik"} onClick={() => setFinding((v) => !v)}>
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

      <div
        ref={box} className={css.crowd} data-dragging={dragging || undefined}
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
            key={f.id} ref={crowd.face(f.id)} type="button" className={css.face} data-out={out || undefined}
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
          <p key={talk.id + talk.text} ref={crowd.follower(talk.id)} className={css.talk} aria-hidden><span><Paper tail="down" />{talk.text}</span></p>
        ) : null}
        <p className={css.hint} aria-live="polite">{notice || (dragging ? (target ? "Lepas untuk menyandingkan" : "Seret ke wajah lain") : "")}</p>
      </div>

      <div className={css.note}>
        <button type="button" className={css.play} aria-label={playing ? "Jeda" : "Putar"}
          onClick={() => { if (playing) return setPlaying(false); if (now >= last) setNow(0); setPlaying(true); }}>
          <svg aria-hidden viewBox="0 0 24 24" width="20" height="20" fill="currentColor">
            {playing ? <path d="M6 4h4v16H6zM14 4h4v16h-4z" /> : <path d="M7 4l14 8-14 8z" />}
          </svg>
        </button>
        <div className={css.wave}>
          {topic.perMonth.map((n, i) => <span key={i} data-on={i <= now || undefined} style={{ height: `${10 + (n / peak) * 90}%` }} />)}
          <input type="range" min={0} max={last} value={Math.min(now, last)} aria-label="Sampai bulan" aria-valuetext={monthName(topic.months[Math.min(now, last)])}
            onChange={(e) => { setPlaying(false); setNow(Number(e.target.value)); }} />
        </div>
        <span className={css.month}>{monthName(topic.months[Math.min(now, last)])}</span>
      </div>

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
        <Link href={`/suara/teks?q=${encodeURIComponent(topic.q)}`}>Semua {topic.total.toLocaleString("id-ID")} ucapan</Link>
      </p>

      {open.length ? (
        <Cerita key={topic.q} q={topic.q} ids={open} faces={topic.faces} origin={origin}
          onPair={(id) => setUrl({ q: topic.q, tokoh: [open[0], id].join(",") }, false)}
          onClose={() => setUrl({ q: topic.q }, false)} />
      ) : null}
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
