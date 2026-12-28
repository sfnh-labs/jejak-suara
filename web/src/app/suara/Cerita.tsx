"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { initials } from "@/lib/design";
import type { Story } from "@/lib/suaraTypes";
import { shareImage } from "./shareImage";
import css from "./cerita.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];

/** One person's words, a picture and a speech bubble at a time; or two people's, side by side. */
export default function Cerita({ q, ids, onClose }: { q: string; ids: string[]; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = dialog.current!;
    if (!d.open) d.showModal();
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = ""; };
  }, []);
  return (
    <dialog ref={dialog} className={css.dialog} aria-label="Ucapan" onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <div className={css.panels} data-two={ids.length > 1 || undefined}>
        {ids.map((id) => <Panel key={id} q={q} id={id} keys={ids.length === 1} />)}
      </div>
      <button type="button" className={css.close} aria-label="Tutup" onClick={onClose}>
        <svg aria-hidden viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" strokeWidth="2.5"><path d="M5 5l14 14M19 5L5 19" /></svg>
      </button>
    </dialog>
  );
}

function Panel({ q, id, keys }: { q: string; id: string; keys: boolean }) {
  const [story, setStory] = useState<Story | null | undefined>();
  const [at, setAt] = useState(0);
  const [note, setNote] = useState("");
  const touch = useRef<number | null>(null);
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
    if (!keys) return;
    const press = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") move(1);
      if (e.key === "ArrowLeft") move(-1);
    };
    window.addEventListener("keydown", press);
    return () => window.removeEventListener("keydown", press);
  }, [keys, move]);

  if (!story) return <section className={css.panel}><p className={css.wait}>{story === null ? "Tidak ada ucapan yang bisa ditampilkan." : "Memuat…"}</p></section>;
  const s = story.quotes[at];
  const when = new Date(new Date(s.date).getTime() + 7 * 3_600_000);
  const share = async () => {
    try { setNote(await shareImage(s, story.portrait)); } catch { setNote("Gambar gagal dibuat"); }
    setTimeout(() => setNote(""), 3000);
  };
  return (
    <section
      className={css.panel} aria-label={story.name}
      onTouchStart={(e) => { touch.current = e.touches[0].clientX; }}
      onTouchEnd={(e) => {
        const by = touch.current === null ? 0 : e.changedTouches[0].clientX - touch.current;
        touch.current = null;
        if (Math.abs(by) > 45) move(by < 0 ? 1 : -1);
      }}
    >
      <div className={css.picture}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        {story.portrait ? <img src={story.portrait} alt="" /> : <span aria-hidden className={css.initials}>{initials(story.name)}</span>}
        <div className={css.who}><b>{story.name}</b><span>{story.role}</span></div>
      </div>
      <div className={css.side}>
        <ol className={css.steps} aria-hidden>{story.quotes.map((x, i) => <li key={x.id} data-on={i <= at || undefined} />)}</ol>
        <div className={css.stage} aria-live="polite">
          <time key={`t${s.id}`} dateTime={s.date} className={css.date}><b>{MONTHS[when.getUTCMonth()]}</b> {when.getUTCFullYear()}</time>
          <blockquote key={s.id} className={css.bubble} data-size={s.quote.length > 260 ? "s" : s.quote.length > 110 ? "m" : "l"}>{s.quote}</blockquote>
        </div>
        <div className={css.controls}>
          <button type="button" className={css.arrow} aria-label="Sebelumnya" disabled={at === 0} onClick={() => move(-1)}>
            <svg aria-hidden viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="2.5"><path d="M15 4l-8 8 8 8" /></svg>
          </button>
          <button type="button" className={css.arrow} aria-label="Berikutnya" disabled={at === count - 1} onClick={() => move(1)}>
            <svg aria-hidden viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" strokeWidth="2.5"><path d="M9 4l8 8-8 8" /></svg>
          </button>
          <span className={css.links}>
            {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.outlets[0] ?? "Berita"} ↗</a> : null}
            <button type="button" onClick={share}>Bagikan</button>
            <span role="status">{note}</span>
          </span>
        </div>
        <p className={css.art}>{count < story.total ? `${count} dari ${story.total} ucapan. ` : ""}Ilustrasi, bukan foto.</p>
      </div>
    </section>
  );
}
