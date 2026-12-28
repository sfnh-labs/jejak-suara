"use client";

import { useRef } from "react";
import { initials } from "@/lib/design";
import type { Face, Stage } from "@/lib/suaraTypes";
import css from "./waktu.module.css";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
export const monthName = (m: string) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;

/**
 * The months as a sound wave, and a line standing at the one on stage: drag
 * it, or tap anywhere, to go there. A pin marks when the words now being
 * said were said.
 */
export default function Waktu({ stage, now, talk, onPick }: {
  stage: Stage; now: number; talk: { face: Face; month: number } | null; onPick: (month: number) => void;
}) {
  const wave = useRef<HTMLDivElement>(null);
  const held = useRef(false);
  const n = stage.months.length, peak = Math.max(...stage.perMonth, 1);
  const place = (i: number) => ({ "--at": `${((i + 0.5) / n) * 100}%` }) as React.CSSProperties;
  const pick = (e: React.PointerEvent) => {
    const r = wave.current!.getBoundingClientRect();
    onPick(Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) / r.width) * n))));
  };
  const count = stage.perMonth[now];
  return (
    <div
      className={css.time}
      onPointerDown={(e) => { held.current = true; e.currentTarget.setPointerCapture(e.pointerId); pick(e); }}
      onPointerMove={(e) => { if (held.current) pick(e); }}
      onPointerUp={() => { held.current = false; }}
      onPointerCancel={() => { held.current = false; }}
    >
      <div ref={wave} className={css.wave}>
        {stage.perMonth.map((c, i) => (
          <span key={stage.months[i]} className={css.bar} data-on={i <= now || undefined} data-now={i === now || undefined}>
            <i style={{ height: `${10 + (c / peak) * 90}%` }} />
          </span>
        ))}
        {/* The keyboard's and screen reader's way in; the pointer drags the line itself. */}
        <input type="range" min={0} max={n - 1} value={now} aria-label="Sampai bulan"
          aria-valuetext={`${monthName(stage.months[now])}, ${count} ucapan`} onChange={(e) => onPick(Number(e.target.value))} />
        <div className={css.line} style={place(now)} aria-hidden />
        <div className={css.tag} style={place(now)} aria-hidden>
          <b>{monthName(stage.months[now])}</b><span>{count} ucapan</span>
        </div>
        {stage.months.map((m, i) => (m.endsWith("-01") ? <span key={m} className={css.year} style={place(i)} aria-hidden>{m.slice(0, 4)}</span> : null))}
        {talk ? (
          <div key={`${talk.face.id}-${talk.month}`} className={css.pin} style={place(talk.month)} aria-hidden>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            {talk.face.avatar ? <img src={talk.face.avatar} alt="" draggable={false} /> : <b>{initials(talk.face.name)}</b>}
          </div>
        ) : null}
      </div>
    </div>
  );
}
