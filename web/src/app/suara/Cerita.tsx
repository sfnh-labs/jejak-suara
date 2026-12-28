"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { firstName, initials } from "@/lib/design";
import type { Face, Story } from "@/lib/suaraTypes";
import { Paper, Seal } from "./Paper";
import { shareImage } from "./shareImage";
import css from "./cerita.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Where on the screen the tapped face was: the story grows out of it and shrinks back. */
export interface Origin { x: number; y: number; r: number }

/** One person's words, a picture and a speech bubble at a time; or two people's, side by side. */
export default function Cerita({ q, ids, faces, origin, held, onPair, onDetail, onClose }: {
  q: string; ids: string[]; faces: Face[]; origin: Origin | null; held: boolean; onPair: (id: string) => void; onDetail: (quote: number) => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const from = useRef(origin);
  const [choosing, setChoosing] = useState(false);

  const circle = useCallback((open: boolean) => {
    const o = from.current ?? { x: window.innerWidth / 2, y: window.innerHeight / 2, r: 0 };
    const all = Math.hypot(Math.max(o.x, window.innerWidth - o.x), Math.max(o.y, window.innerHeight - o.y));
    const small = `circle(${o.r}px at ${o.x}px ${o.y}px)`, big = `circle(${all}px at ${o.x}px ${o.y}px)`;
    return dialog.current!.animate({ clipPath: open ? [small, big] : [big, small] },
      { duration: calm() ? 0 : open ? 520 : 340, easing: "cubic-bezier(0.6, 0, 0.2, 1)", fill: "both" });
  }, []);
  useEffect(() => {
    const d = dialog.current!;
    if (d.open) return;
    d.showModal();
    d.focus();
    circle(true);
  }, [circle]);
  const close = () => { circle(false).onfinish = onClose; };

  return (
    <dialog ref={dialog} tabIndex={-1} className={css.dialog} aria-label="Ucapan" onCancel={(e) => { e.preventDefault(); close(); }}>
      <div className={css.panels} data-two={ids.length > 1 || undefined}>
        {ids.map((id) => <Panel key={id} q={q} id={id} alone={ids.length === 1} hold={choosing || held} onDetail={onDetail} />)}
      </div>
      {ids.length === 1 && faces.length > 1 ? (
        <div className={css.tray} data-open={choosing || undefined}>
          <button type="button" className={css.pair} aria-expanded={choosing} onClick={() => setChoosing((v) => !v)}>
            {choosing ? "Batal" : "Sandingkan"}
          </button>
          {choosing ? (
            <div className={css.pick}>
              {faces.filter((f) => f.id !== ids[0]).map((f, i) => (
                <button key={f.id} type="button" style={{ animationDelay: `${i * 30}ms` }} onClick={() => { setChoosing(false); onPair(f.id); }}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  {f.avatar ? <img src={f.avatar} alt="" /> : <b aria-hidden>{initials(f.name)}</b>}
                  <span>{f.name.length <= 10 ? f.name : firstName(f.name)}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
      <button type="button" className={css.close} aria-label="Tutup" onClick={close}>
        <svg aria-hidden viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><path d="M5 5l14 14M19 5L5 19" /></svg>
      </button>
    </dialog>
  );
}

function Panel({ q, id, alone, hold, onDetail }: { q: string; id: string; alone: boolean; hold: boolean; onDetail: (quote: number) => void }) {
  const [story, setStory] = useState<Story | null | undefined>();
  const [at, setAt] = useState(0);
  // Alone, it moves on by itself like a story; two side by side wait for the reader.
  const [auto, setAuto] = useState(() => alone && !calm());
  const [pressed, setPressed] = useState(false);
  const [note, setNote] = useState("");
  // Where the picture stands beside the words, the tail points to it.
  const [wide] = useState(() => matchMedia("(min-width: 900px)").matches);
  const press = useRef<{ x: number; at: number } | null>(null);
  const count = story?.quotes.length ?? 0;
  const move = useCallback((by: number) => setAt((i) => Math.max(0, Math.min(count - 1, i + by))), [count]);

  useEffect(() => {
    let live = true;
    fetch(`/suara/cerita?${new URLSearchParams({ q, tokoh: id })}`)
      .then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((s) => { if (live) setStory(s); });
    return () => { live = false; };
  }, [q, id]);
  useEffect(() => {
    if (!alone || hold) return;
    const key = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") move(1);
      if (e.key === "ArrowLeft") move(-1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [alone, hold, move]);

  if (!story) return <section className={css.panel}><p className={css.wait}>{story === null ? "Tidak ada ucapan yang bisa ditampilkan." : ""}</p></section>;
  const s = story.quotes[at], words = s.quote.split(" ");
  const when = new Date(new Date(s.date).getTime() + 7 * 3_600_000);
  const running = auto && alone && !pressed && !hold;
  const share = async () => {
    setAuto(false);
    try { setNote(await shareImage(s, story.portrait)); } catch { setNote("Gambar gagal dibuat"); }
    setTimeout(() => setNote(""), 3000);
  };
  return (
    <section
      className={css.panel} aria-label={story.name}
      // Tap the left edge to go back and elsewhere to go on; hold to stop; swipe either way.
      onPointerDown={(e) => {
        if ((e.target as Element).closest("a, button")) return;
        press.current = { x: e.clientX, at: e.timeStamp };
        setPressed(true);
      }}
      onPointerUp={(e) => {
        const p = press.current;
        press.current = null;
        setPressed(false);
        if (!p) return;
        const by = e.clientX - p.x, r = e.currentTarget.getBoundingClientRect();
        if (Math.abs(by) > 45) move(by < 0 ? 1 : -1);
        else if (e.timeStamp - p.at < 300) move(e.clientX - r.left < r.width * 0.25 ? -1 : 1);
      }}
      onPointerCancel={() => { press.current = null; setPressed(false); }}
    >
      <div className={css.picture}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {story.portrait ? <img src={story.portrait} alt="" draggable={false} data-shot={at % 3} /> : <span aria-hidden className={css.initials}>{initials(story.name)}</span>}
      </div>
      <ol className={css.steps} aria-hidden>
        {story.quotes.map((x, i) => (
          <li key={x.id} data-done={i < at || (i === at && !auto) || undefined}>
            {i === at && auto && alone ? (
              <span style={{ animationDuration: `${Math.max(4500, 2200 + words.length * 330)}ms`, animationPlayState: running ? "running" : "paused" }}
                onAnimationEnd={() => (at < count - 1 ? move(1) : setAuto(false))} />
            ) : null}
          </li>
        ))}
      </ol>
      <div className={css.who}><b>{story.name}</b><span>{story.role}</span></div>
      <div className={css.stage}>
        <blockquote key={s.id} className={css.bubble} data-size={s.quote.length > 260 ? "s" : s.quote.length > 110 ? "m" : "l"} aria-live="polite">
          <Paper tail={alone && wide ? "left" : "up"} />
          <span className={css.date}><Seal month={MONTHS[when.getUTCMonth()]} year={when.getUTCFullYear()} iso={s.date} /></span>
          {words.map((w, i) => <span key={i} className={css.word} style={{ animationDelay: `${Math.min(i * 42, 1600)}ms` }}>{w} </span>)}
        </blockquote>
        <p className={css.links}>
          <button type="button" className={css.more} onClick={() => onDetail(s.id)}>{s.judged ? "Reaksi publik" : "Lihat detail"} →</button>
          {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.outlets[0] ?? "Berita"} ↗</a> : null}
          <button type="button" onClick={share}>Bagikan</button>
          {alone && count > 1 ? <button type="button" onClick={() => { if (!auto && at === count - 1) setAt(0); setAuto((v) => !v); }}>{auto ? "Jeda" : "Putar"}</button> : null}
          <span role="status">{note}</span>
        </p>
        <p className={css.art}>{count < story.total ? `${count} dari ${story.total} ucapan. ` : ""}Ilustrasi, bukan foto.</p>
      </div>
    </section>
  );
}
