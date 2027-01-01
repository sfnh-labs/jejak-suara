"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { initials, sentimentLabel } from "@/lib/design";
import type { Detail, Reaction } from "@/lib/suaraTypes";
import { Seal } from "./Paper";
import css from "./catatan.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const STANCES = [["negative", "menolak"], ["neutral", "netral"], ["positive", "mendukung"]] as const;
type Stance = (typeof STANCES)[number][0];

/** The record behind a quote, on a sheet slid over the stage: the public's reaction first, then the news. */
export default function Catatan({ id, onClose }: { id: number; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [d, setD] = useState<Detail | null | undefined>();
  useEffect(() => {
    let live = true;
    fetch(`/suara/catatan?id=${id}`).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((x) => { if (live) setD(x); });
    return () => { live = false; };
  }, [id]);
  useEffect(() => {
    const el = dialog.current!;
    if (el.open) return;
    el.showModal();
    el.focus();
  }, []);
  const close = () => {
    const el = dialog.current!;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return onClose();
    const down = innerWidth <= 700;
    el.animate({ transform: ["none", down ? "translateY(105%)" : "translateX(105%)"] }, { duration: 240, easing: "ease-in", fill: "forwards" }).onfinish = onClose;
  };
  const when = d ? new Date(new Date(d.date).getTime() + 7 * 3_600_000) : null;
  return (
    <dialog
      ref={dialog} tabIndex={-1} className={css.sheet} aria-label="Detail ucapan" onCancel={(e) => { e.preventDefault(); close(); }}
      onPointerDown={(e) => { e.stopPropagation(); if (e.target === e.currentTarget) close(); }}
    >
      <button type="button" className={css.close} aria-label="Tutup detail" onClick={close}>
        <svg aria-hidden viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><path d="M5 5l14 14M19 5L5 19" /></svg>
      </button>
      <div className={css.body} data-body>
        {d && when ? (
          <>
            <header className={css.who}>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {d.avatar ? <img src={d.avatar} alt="" /> : <span aria-hidden>{initials(d.name)}</span>}
              <div><b>{d.name}</b><small>{d.role}</small></div>
              <Seal month={MONTHS[when.getUTCMonth()]} year={when.getUTCFullYear()} iso={d.date} />
            </header>
            <blockquote className={css.quote}>“{d.quote}”</blockquote>

            <h2>Reaksi publik</h2>
            {d.reaction ? (
              <>
                <Faces of={d.reaction} title={`Soal beritanya: ${sentimentLabel(d.reaction.score).toLowerCase()}`} />
                {d.toward ? <Faces of={d.toward} title={`Soal ${d.toward.name}: ${sentimentLabel(d.toward.score).toLowerCase()}`} small /> : null}
                <p className={css.note}>
                  Komentar YouTube pada <strong>berita ini</strong>, bukan khusus pada ucapan di atas. Dinilai otomatis.
                  {d.coordinated ? ` ${d.coordinated}% komentar berpola seragam, bisa jadi terkoordinasi.` : ""}
                </p>
                {d.comments.length ? (
                  <ul className={css.comments}>
                    {d.comments.map((c, i) => <li key={i}><Mood stance={c.stance} /><p>{c.text}{c.likes ? <small> ♥ {c.likes.toLocaleString("id-ID")}</small> : null}</p></li>)}
                  </ul>
                ) : null}
              </>
            ) : (
              <p className={css.none}>
                {d.collected ? `Baru ${d.collected} komentar pada berita ini, terlalu sedikit untuk dinilai.` : "Belum ada komentar publik yang terkumpul untuk berita ini."}
              </p>
            )}

            <h2>Beritanya</h2>
            <h3>{d.title}</h3>
            {d.summary.length ? <ul className={css.facts}>{d.summary.slice(0, 3).map((s, i) => <li key={i}>{s}</li>)}</ul> : null}
            <p className={css.links}>
              {d.record ? <Link href={d.record} className={css.full}>Catatan lengkap →</Link> : null}
              {(d.sources.length ? d.sources.slice(0, 5) : d.url ? [{ source: d.outlets[0] ?? "Berita", url: d.url, title: d.title }] : [])
                .map((s) => <a key={s.url} href={s.url} title={s.title} target="_blank" rel="noreferrer">{s.source} ↗</a>)}
              {d.sources.length > 5 ? <span>+{d.sources.length - 5} media</span> : null}
            </p>
          </>
        ) : <p className={css.none}>{d === null ? "Detail ucapan ini tidak bisa dibuka." : "Membuka…"}</p>}
      </div>
    </dialog>
  );
}

/** Ten faces, each a tenth of the comments, shared out by largest remainder. */
function Faces({ of, title, small }: { of: Reaction; title: string; small?: boolean }) {
  const parts = STANCES.map(([k]) => ({ k, n: Math.floor((of[k] / of.total) * 10), rest: ((of[k] / of.total) * 10) % 1 }));
  for (let left = 10 - parts.reduce((a, p) => a + p.n, 0); left > 0; left--) {
    const most = parts.reduce((a, b) => (b.rest > a.rest ? b : a));
    most.n++;
    most.rest = -1;
  }
  const row = parts.flatMap((p) => Array<Stance>(p.n).fill(p.k));
  return (
    <figure className={css.faces} data-small={small || undefined}>
      <figcaption>{title}</figcaption>
      <div aria-hidden>{row.map((k, i) => <span key={i} style={{ animationDelay: `${180 + i * 55}ms` }}><Mood stance={k} /></span>)}</div>
      <p>{STANCES.map(([k, word]) => <span key={k} data-stance={k}><b>{Math.round((of[k] / of.total) * 100)}%</b> {word}</span>)}<span>dari {of.total.toLocaleString("id-ID")} komentar</span></p>
    </figure>
  );
}

/** A face as carved for a print. The mouth tells it as much as the colour. */
function Mood({ stance }: { stance: Stance }) {
  return (
    <svg className={css.mood} data-stance={stance} viewBox="0 0 40 40" role="img" aria-label={STANCES.find(([k]) => k === stance)![1]}>
      <circle cx="20" cy="20" r="17" fill="currentColor" stroke="var(--color-ink)" strokeWidth="2.6" />
      <g fill="none" stroke="var(--color-ink)" strokeWidth="2.8" strokeLinecap="round">
        {stance === "negative" ? <path d="M10.5 13.5l6 3M29.5 13.5l-6 3M13.5 28.5q6.5-6.5 13 0" /> : null}
        {stance === "neutral" ? <path d="M13.5 16.5h.01M26.5 16.5h.01M14 26.5h12" /> : null}
        {stance === "positive" ? <path d="M11.5 17q2.5-3.5 5 0M23.5 17q2.5-3.5 5 0M12.5 24q7.5 8 15 0" /> : null}
      </g>
    </svg>
  );
}
