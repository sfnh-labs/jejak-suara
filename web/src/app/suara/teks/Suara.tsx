"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { formatDate, initials } from "@/lib/design";
import { GROUPS } from "@/lib/groups";
import type { SuaraQuote, SuaraResult, SuaraSpeaker } from "@/lib/suaraTypes";
import { shareImage } from "../shareImage";
import css from "./suara.module.css";

const TOPICS = ["MBG", "ijazah", "IKN", "korupsi", "tarif", "upah", "banjir", "Palestina"];
const MAX_PICKED = 3;
const SPEAKERS_SHOWN = 14;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
const monthLabel = (m: string) => `${MONTHS[Number(m.slice(5)) - 1]} ${m.slice(0, 4)}`;

/** Every month from the first to the last, so a quiet one shows as a gap. */
function fillMonths(months: SuaraResult["months"]): SuaraResult["months"] {
  if (!months.length) return [];
  const count = new Map(months.map((m) => [m.month, m.count]));
  const out: SuaraResult["months"] = [];
  let [y, m] = months[0].month.split("-").map(Number);
  const last = months[months.length - 1].month;
  for (;;) {
    const key = `${y}-${String(m).padStart(2, "0")}`;
    out.push({ month: key, count: count.get(key) ?? 0 });
    if (key >= last) return out;
    if (++m > 12) { m = 1; y++; }
  }
}

export default function Suara() {
  const router = useRouter();
  const params = useSearchParams();
  const q = params.get("q") ?? "";
  const picked = useMemo(() => (params.get("tokoh") ?? "").split(",").filter(Boolean), [params]);
  const from = params.get("dari"), to = params.get("sampai");
  const group = params.get("grup"), wide = params.get("luas") === "1", oldest = params.get("urut") === "lama";

  const [typed, setTyped] = useState(q);
  const [result, setResult] = useState<SuaraResult | null>(null);
  const [more, setMore] = useState<SuaraQuote[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [allSpeakers, setAllSpeakers] = useState(false);
  // Names stay known when a filter leaves a picked figure with no quotes.
  const known = useRef(new Map<string, SuaraSpeaker>());

  /** The URL holds the search, so it can be shared and Back works. */
  const go = (over: Record<string, string | null>, replace = false) => {
    const p = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(over)) if (v) p.set(k, v); else p.delete(k);
    router[replace ? "replace" : "push"](`/suara/teks?${p}`, { scroll: false });
  };

  const key = params.toString();
  const latest = useRef(key);
  useEffect(() => { latest.current = key; }, [key]);

  useEffect(() => {
    const stop = new AbortController();
    setMore([]);
    if (!q.trim()) { setResult(null); setBusy(false); return; }
    setBusy(true);
    setFailed(false);
    fetch(`/suara/cari?${key}`, { signal: stop.signal })
      .then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); })
      .then((r: SuaraResult) => {
        for (const s of r.speakers) known.current.set(s.id, s);
        setResult(r);
        setBusy(false);
      })
      .catch(() => { if (!stop.signal.aborted) { setFailed(true); setBusy(false); } });
    return () => stop.abort();
  }, [key, q]);

  // Back, forward and the topic chips change the box too.
  useEffect(() => { setTyped(q); }, [q]);
  useEffect(() => {
    if (typed.trim() === q.trim()) return;
    const t = setTimeout(() => go({ q: typed.trim(), tokoh: null, dari: null, sampai: null }, true), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed]);

  const toggle = (id: string) => {
    const next = picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id].slice(-MAX_PICKED);
    go({ tokoh: next.join(",") });
  };

  const loadMore = async () => {
    if (!result) return;
    const r = await fetch(`/suara/cari?${key}&mulai=${result.quotes.length + more.length}`);
    // The search may have changed while this was on its way.
    if (r.ok && latest.current === key) { const j = (await r.json()) as SuaraResult; setMore((m) => [...m, ...j.quotes]); }
  };

  const months = useMemo(() => fillMonths(result?.months ?? []), [result]);
  const quotes = result ? [...result.quotes, ...more] : [];
  const speakers = result ? (allSpeakers ? result.speakers : result.speakers.slice(0, SPEAKERS_SHOWN)) : [];
  const show = (s: SuaraQuote, who = true) => <Quote key={s.id} item={s} phrases={result!.phrases} who={who} onPick={toggle} />;

  return (
    <>
      <header className={css.head}>
        <div className="eyebrow">Cari ucapan</div>
        <h1 className={css.title}>Apa kata mereka soal…</h1>
        <label className={css.box}>
          <span className="sr-only">Topik</span>
          <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="ketik topik, mis. ijazah" autoFocus />
          {busy ? <span className={css.busy} role="status">mencari…</span> : null}
        </label>
        <div className={css.topics}>
          {TOPICS.map((t) => (
            <button key={t} type="button" className="dir-chip" aria-current={q.toLowerCase() === t.toLowerCase() ? "true" : undefined}
              onClick={() => go({ q: t, tokoh: null, dari: null, sampai: null })}>{t}</button>
          ))}
        </div>
      </header>

      {failed ? <p className={css.empty}>Pencarian gagal. Coba lagi.</p> : null}
      {!q && !failed ? (
        <p className={css.empty}>Pilih topik di atas, atau ketik sendiri. Setiap kutipan tertaut ke beritanya.</p>
      ) : null}

      {result && q ? (
        <div className={css.body} aria-busy={busy}>
          {months.length > 1 ? <Months months={months} from={from} to={to} onRange={(a, b) => go({ dari: a, sampai: b })} /> : null}

          <div className={css.filters}>
            <div className="dir-chips dir-chips--small">
              <button type="button" className="dir-chip" aria-current={!group ? "true" : undefined} onClick={() => go({ grup: null, tokoh: null })}>Semua</button>
              {GROUPS.map((g) => (
                <button key={g.id} type="button" className="dir-chip" aria-current={group === g.id ? "true" : undefined}
                  onClick={() => go({ grup: g.id, tokoh: null })}>{g.label}</button>
              ))}
            </div>
            <label className={css.check}>
              <input type="checkbox" checked={wide} onChange={(e) => go({ luas: e.target.checked ? "1" : null })} />
              Termasuk berita yang judulnya menyebut topik ini
            </label>
          </div>

          <section aria-labelledby="siapa">
            <h2 id="siapa" className={css.h2}>Siapa yang bicara <small>pilih satu untuk dulu &amp; kini, dua atau tiga untuk dibandingkan</small></h2>
            <div className={css.people}>
              {picked.filter((id) => !speakers.some((s) => s.id === id)).map((id) => {
                const s = result.speakers.find((x) => x.id === id) ?? { ...(known.current.get(id) ?? { id, name: id, role: "", avatar: null }), count: 0 };
                return <Person key={id} s={s} on onClick={() => toggle(id)} />;
              })}
              {speakers.map((s) => <Person key={s.id} s={s} on={picked.includes(s.id)} onClick={() => toggle(s.id)} />)}
              {result.speakers.length > SPEAKERS_SHOWN ? (
                <button type="button" className={css.moreppl} onClick={() => setAllSpeakers((v) => !v)}>
                  {allSpeakers ? "Lebih sedikit" : `+${result.speakers.length - SPEAKERS_SHOWN} lagi`}
                </button>
              ) : null}
            </div>
          </section>

          {result.ends ? (
            <section aria-labelledby="dulu">
              <h2 id="dulu" className={css.h2}>Dulu &amp; kini <small>ucapan pertama dan terbaru yang kami catat</small></h2>
              <div className={css.ends}>{result.ends.map((e) => show(e, false))}</div>
            </section>
          ) : null}

          <section aria-labelledby="ucapan">
            <div className={css.listhead}>
              <h2 id="ucapan" className={css.h2}>
                {result.total.toLocaleString("id-ID")} kutipan{from ? <small>{monthLabel(from)}{to && to !== from ? ` – ${monthLabel(to)}` : ""}</small> : null}
              </h2>
              <button type="button" className={css.text} onClick={() => go({ urut: oldest ? null : "lama" })}>
                {oldest ? "↑ Terlama dulu" : "↓ Terbaru dulu"}
              </button>
              {picked.length || from || group ? (
                <button type="button" className={css.text} onClick={() => go({ tokoh: null, dari: null, sampai: null, grup: null })}>Hapus saringan</button>
              ) : null}
            </div>
            {!result.total ? <p className={css.empty}>Tidak ada kutipan yang cocok.</p> : null}
            {picked.length > 1 ? (
              <div className={css.columns} style={{ "--cols": picked.length } as React.CSSProperties}>
                {picked.map((id) => {
                  const n = result.speakers.find((s) => s.id === id)?.count ?? 0;
                  const list = result.perFigure[id] ?? [];
                  return (
                    <div key={id}>
                      <h3 className={css.colhead}>{known.current.get(id)?.name ?? id} <small>{n} kutipan{n > list.length ? `, ${list.length} ditampilkan` : ""}</small></h3>
                      {list.length ? list.map((x) => show(x, false)) : <p className={css.empty}>Tidak ada kutipan.</p>}
                    </div>
                  );
                })}
              </div>
            ) : (
              <>
                <div className={css.list}>{quotes.map((x) => show(x, !picked.length))}</div>
                {quotes.length < result.total ? (
                  <button type="button" className="dir-more-btn" onClick={loadMore}>Muat lagi</button>
                ) : null}
              </>
            )}
          </section>
          <p className={css.note}>
            Kutipan ditampilkan sebagaimana diberitakan. Pembicaranya sebagian besar dicocokkan otomatis dan bisa keliru; periksa beritanya.
          </p>
        </div>
      ) : null}
    </>
  );
}

function Person({ s, on, onClick }: { s: SuaraSpeaker; on: boolean; onClick: () => void }) {
  return (
    <button type="button" className={css.person} aria-pressed={on} onClick={onClick} title={s.role}>
      <Avatar src={s.avatar} name={s.name} />
      <span className={css.pname}>{s.name}</span>
      <span className={css.pcount}>{s.count}</span>
    </button>
  );
}

function Avatar({ src, name }: { src: string | null; name: string }) {
  // eslint-disable-next-line @next/next/no-img-element
  return src ? <img src={src} alt="" className={css.avatar} /> : <span aria-hidden className={css.avatar}>{initials(name)}</span>;
}

/** Quotes per month: tap one to see it alone, drag across several for a span. */
function Months({ months, from, to, onRange }: {
  months: SuaraResult["months"]; from: string | null; to: string | null; onRange: (a: string | null, b: string | null) => void;
}) {
  const [drag, setDrag] = useState<[string, string] | null>(null);
  const max = Math.max(...months.map((m) => m.count));
  const [a, b] = drag ? [...drag].sort() : [from, to ?? from];
  const inside = (m: string) => !a || (m >= a && m <= (b ?? a));
  const at = (e: React.PointerEvent) =>
    (document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-month]") as HTMLElement | null)?.dataset.month;
  const pick = (x: string, y: string) => (from === x && (to ?? from) === y ? onRange(null, null) : onRange(x, y));
  return (
    <section aria-label="Kutipan per bulan">
      <div
        className={css.months}
        onPointerDown={(e) => { const m = at(e); if (m) { e.currentTarget.setPointerCapture(e.pointerId); setDrag([m, m]); } }}
        onPointerMove={(e) => { if (!drag) return; const m = at(e); if (m && m !== drag[1]) setDrag([drag[0], m]); }}
        onPointerUp={(e) => { if (drag) { const [x, y] = [drag[0], at(e) ?? drag[1]].sort(); setDrag(null); pick(x, y); } }}
        onPointerCancel={() => setDrag(null)}
      >
        {months.map((m, i) => (
          <button key={m.month} type="button" data-month={m.month} className={css.bar} data-in={inside(m.month) || undefined}
            aria-label={`${monthLabel(m.month)}: ${m.count} kutipan`} aria-pressed={Boolean(a) && inside(m.month)} title={`${monthLabel(m.month)}: ${m.count}`}
            // Pointer taps are handled above; this is the keyboard's.
            onClick={(e) => { if (e.detail === 0) pick(m.month, m.month); }}>
            <span className={css.fill} style={{ height: m.count ? `${Math.max(4, (m.count / max) * 100)}%` : 0 }} />
            {m.month.endsWith("-01") || (i === 0 && !months.slice(1, 5).some((x) => x.month.endsWith("-01"))) ? <span className={css.tick}>{monthLabel(m.month)}</span> : null}
          </button>
        ))}
      </div>
      <p className={css.hint}>Ketuk satu bulan, atau geser untuk memilih rentang.</p>
    </section>
  );
}

function Marked({ text, phrases }: { text: string; phrases: string[] }) {
  const words = phrases.length > 1 ? phrases.map((p) => p.replace(/ /g, "\\s+")) : (phrases[0] ?? "").split(" ").filter(Boolean);
  if (!words.length) return <>{text}</>;
  // Split keeps the matched pieces at odd places.
  const parts = text.split(new RegExp(`(?<![\\p{L}\\p{N}])((?:${words.join("|")})[\\p{L}\\p{N}]*)`, "giu"));
  return <>{parts.map((p, i) => (i % 2 ? <mark key={i} className={css.mark}>{p}</mark> : p))}</>;
}

function Quote({ item, phrases, who, onPick }: { item: SuaraQuote; phrases: string[]; who: boolean; onPick: (id: string) => void }) {
  const [context, setContext] = useState<{ before: string; quote: string; after: string } | null | undefined>();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const expand = async () => {
    setOpen((v) => !v);
    if (context === undefined) {
      const r = await fetch(`/suara/konteks?id=${item.id}`).catch(() => null);
      setContext(r?.ok ? await r.json() : null);
    }
  };
  const share = async () => {
    try { setNote(await shareImage(item)); } catch { setNote("Gambar gagal dibuat"); }
    setTimeout(() => setNote(""), 3000);
  };
  const [first, ...others] = item.outlets;
  return (
    <article className={css.quote}>
      {who ? (
        <button type="button" className={css.by} onClick={() => onPick(item.figure)}>
          <Avatar src={item.avatar} name={item.name} />
          <span><b>{item.name}</b><small>{item.role}</small></span>
        </button>
      ) : null}
      <time className={css.date} dateTime={item.date}>{formatDate(item.date)}</time>
      <blockquote className={css.words}>“<Marked text={item.quote} phrases={phrases} />”</blockquote>
      <p className={css.src}>
        {item.record ? <Link href={item.record} className="link-subtle">{item.title}</Link> : item.title}
      </p>
      {open ? (
        <p className={css.context}>
          {context === undefined ? "Memuat…" : context ? <>{context.before}<b>{context.quote}</b>{context.after}</> : "Kutipan ini tidak ditemukan persis di teks berita yang kami simpan."}
        </p>
      ) : null}
      <div className={css.actions}>
        {item.url ? <a href={item.url} target="_blank" rel="noreferrer" className="link">{first ?? "Berita"} ↗</a> : null}
        {others.length ? <span title={others.join(", ")}>+{others.length} media</span> : null}
        <button type="button" className={css.text} aria-expanded={open} onClick={expand}>{open ? "Tutup konteks" : "Lihat konteks"}</button>
        <button type="button" className={css.text} onClick={share}>Bagikan</button>
        <span role="status">{note}</span>
      </div>
    </article>
  );
}
