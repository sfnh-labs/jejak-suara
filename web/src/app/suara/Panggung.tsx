"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { firstName, initials } from "@/lib/design";
import type { Stage } from "@/lib/suaraTypes";
import Cerita from "./Cerita";
import { pack } from "./pack";
import css from "./panggung.module.css";

const MONTHS = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"];
const monthName = (m: string) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;
const STEP_MS = 420;

/** The crowd on a topic: a face each, as large as how often they spoke of it. */
export default function Panggung({ q, stage }: { q: string; stage: Stage }) {
  const router = useRouter();
  const params = useSearchParams();
  const open = useMemo(() => (params.get("tokoh") ?? "").split(",").filter(Boolean).slice(0, 2), [params]);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const last = stage.months.length - 1;
  const [now, setNow] = useState(last);
  const [playing, setPlaying] = useState(false);
  const [pairing, setPairing] = useState<string[] | null>(null);

  useEffect(() => {
    const el = box.current!;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    measure();
    return () => watch.disconnect();
  }, []);

  useEffect(() => {
    if (!playing) return;
    if (now >= last) { setPlaying(false); return; }
    const t = setTimeout(() => setNow(now + 1), STEP_MS);
    return () => clearTimeout(t);
  }, [playing, now, last]);

  const phone = (size?.w ?? 0) < 600;
  const faces = useMemo(() => stage.faces.slice(0, phone ? 12 : undefined), [stage, phone]);
  const circles = useMemo(
    () => (size ? pack(faces.map((f) => f.count), size.w, size.h, phone ? 27 : 34) : []), [faces, size, phone]);
  const soFar = useMemo(
    () => faces.map((f) => f.perMonth.slice(0, now + 1).reduce((a, b) => a + b, 0)), [faces, now]);
  // "Ahmad" twice in one crowd says nothing: those get their second name too. "Cak Imin" stays whole.
  const short = useMemo(() => {
    const firsts = faces.map((f) => firstName(f.name));
    return faces.map((f, i) => (f.name.length <= 10 ? f.name : firsts.filter((x) => x === firsts[i]).length > 1 ? f.name.split(" ").slice(0, 2).join(" ") : firsts[i]));
  }, [faces]);
  const others = stage.others + stage.faces.length - faces.length;
  const peak = Math.max(...stage.perMonth);

  const show = (ids: string[]) => {
    const p = new URLSearchParams({ q });
    if (ids.length) p.set("tokoh", ids.join(","));
    router.push(`/suara?${p}`, { scroll: false });
  };
  const tap = (id: string) => {
    if (!pairing) return show([id]);
    const next = pairing.includes(id) ? pairing.filter((x) => x !== id) : [...pairing, id];
    if (next.length === 2) { setPairing(null); show(next); } else setPairing(next);
  };

  return (
    <>
      <div className={css.bar}>
        <p aria-live="polite">{pairing ? (pairing.length ? "Pilih satu lagi" : "Pilih dua wajah") : "Ketuk wajahnya"}</p>
        <button type="button" className={css.pair} aria-pressed={pairing !== null} onClick={() => setPairing(pairing ? null : [])}>
          {pairing ? "Batal" : "Sandingkan dua orang"}
        </button>
      </div>

      <div ref={box} className={css.crowd} data-pairing={pairing ? "" : undefined}>
        {now < last || playing ? <span aria-hidden className={css.when}>{monthName(stage.months[now])}</span> : null}
        {circles.map((c, i) => {
          const f = faces[i], n = soFar[i];
          return (
            <button
              key={f.id} type="button" className={css.face} onClick={() => tap(f.id)} disabled={!n}
              aria-pressed={pairing ? pairing.includes(f.id) : undefined} title={`${f.name} · ${n} ucapan`}
              aria-label={`${f.name}, ${n} ucapan`}
              style={{
                left: c.x - c.r, top: c.y - c.r, width: c.r * 2, height: c.r * 2, fontSize: Math.max(11, Math.min(18, c.r / 4)),
                transform: `scale(${n ? Math.max(0.3, Math.sqrt(n / f.count)) : 0})`,
              }}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {f.avatar ? <img src={f.avatar} alt="" draggable={false} /> : <span className={css.initials} style={{ fontSize: c.r * 0.6 }}>{initials(f.name)}</span>}
              <span className={css.name}>{c.r > 52 ? f.name : short[i]}</span>
              {c.r > 40 ? <span className={css.count}>{n}</span> : null}
            </button>
          );
        })}
      </div>

      {last > 0 ? (
        <div className={css.time}>
          <button type="button" className={css.play} aria-label={playing ? "Jeda" : "Putar dari awal"}
            onClick={() => { if (playing) return setPlaying(false); if (now >= last) setNow(0); setPlaying(true); }}>
            <svg aria-hidden viewBox="0 0 24 24" width="24" height="24" fill="currentColor">
              {playing ? <path d="M6 4h4v16H6zM14 4h4v16h-4z" /> : <path d="M7 4l14 8-14 8z" />}
            </svg>
          </button>
          <div className={css.track}>
            <div aria-hidden className={css.bars}>
              {stage.perMonth.map((n, i) => (
                <span key={stage.months[i]} data-on={i <= now || undefined} style={{ height: n ? `${Math.max(6, (n / peak) * 100)}%` : 0 }} />
              ))}
            </div>
            <input type="range" min={0} max={last} value={now} aria-label="Sampai bulan" aria-valuetext={monthName(stage.months[now])}
              onChange={(e) => { setPlaying(false); setNow(Number(e.target.value)); }} />
            <div className={css.ends}><span>{monthName(stage.months[0])}</span><span>{monthName(stage.months[last])}</span></div>
          </div>
        </div>
      ) : null}

      <p className={css.foot}>
        Makin besar wajahnya, makin sering ia bicara soal ini.{" "}
        <Link href={`/suara/teks?q=${encodeURIComponent(q)}`} className="link">
          Lihat semua {stage.total.toLocaleString("id-ID")} ucapan{others ? ` dari ${stage.faces.length + stage.others} orang` : ""}
        </Link>
      </p>

      {open.length ? <Cerita key={open.join()} q={q} ids={open} onClose={() => show([])} /> : null}
    </>
  );
}
