"use client";

import { useState } from "react";
import { MUTED, input } from "./ui";

const CHEVRON = `url("data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="12" height="8" viewBox="0 0 12 8"><path d="M1 1.5l5 5 5-5" fill="none" stroke="#6b6250" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>')}")`;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];
// The spellings a stored period may use for a month: Indonesian or English, short or long.
const MONTH_KEYS: Record<string, number> = {
  jan: 0, feb: 1, mar: 2, apr: 3, mei: 4, may: 4, jun: 5, jul: 6, agu: 7, agt: 7, aug: 7, sep: 8, okt: 9, oct: 9, nov: 10, des: 11, dec: 11,
};
// Stored periods read "2024 – kini"; the picker writes them the same way.
const NOW = "kini";

interface End { month: string; year: string }

function parseEnd(s: string): End | null {
  const t = s.trim();
  if (!t) return { month: "", year: "" };
  if (/^(sekarang|kini|now|present)$/i.test(t)) return { month: "", year: NOW };
  const m = /^(?:([a-z]+)\.?\s+)?(\d{4})$/i.exec(t);
  if (!m) return null;
  if (!m[1]) return { month: "", year: m[2] };
  const i = MONTH_KEYS[m[1].slice(0, 3).toLowerCase()];
  return i === undefined ? null : { month: MONTHS[i], year: m[2] };
}

/** "Okt 2024 – kini", "2019 – 2024", "2024" into its two ends; null when it is free text. */
export function parsePeriod(s: string): [End, End] | null {
  const parts = s.split(/\s*[–—-]\s*/);
  if (parts.length > 2) return null;
  let from = parseEnd(parts[0] ?? "");
  let to = parseEnd(parts[1] ?? "");
  // "kini" on its own: an office held now, start unknown.
  if (parts.length === 1 && from?.year === NOW) [from, to] = [{ month: "", year: "" }, from];
  if (!from || !to || from.year === NOW) return null;
  return [from, to];
}

function side(e: End): string {
  if (e.year === NOW) return NOW;
  return e.year ? [e.month, e.year].filter(Boolean).join(" ") : "";
}

/** The two ends back into the one string the CV stores. */
export function formatPeriod(from: End, to: End): string {
  const a = side(from);
  const b = side(to);
  return a && b ? `${a} – ${b}` : a || b;
}

/**
 * An office's period as two pickers, start and end, each a year with the
 * month optional; the end can also be "kini". It submits the one
 * `pos_period` string the CV has always stored ("Okt 2024 – kini"), so a
 * row keeps exactly one period field. A stored period that is free text
 * ("periode kedua") stays a text box rather than being lost.
 */
export function PeriodPicker({ defaultValue, main }: { defaultValue: string; main: boolean }) {
  const parsed = parsePeriod(defaultValue);
  const [from, setFrom] = useState<End>(parsed?.[0] ?? { month: "", year: "" });
  const [to, setTo] = useState<End>(parsed?.[1] ?? { month: "", year: "" });
  if (!parsed) {
    return <input name="pos_period" defaultValue={defaultValue} aria-label="Periode" style={{ ...input, width: "100%" }} />;
  }
  const thisYear = new Date().getFullYear();
  const years = Array.from({ length: thisYear + 1 - 1945 + 1 }, (_, i) => String(thisYear + 1 - i));
  // The browser's own arrow sits tight against the edge; this one keeps 10px
  // of air on the right and room for the text beside it.
  const select = {
    ...input, width: "100%", minWidth: 0, fontWeight: 400,
    appearance: "none", WebkitAppearance: "none", paddingRight: 30,
    backgroundImage: CHEVRON, backgroundRepeat: "no-repeat", backgroundPosition: "right 10px center", backgroundSize: "12px 8px",
  } as const;
  const row = (label: string, value: End, set: (e: End) => void, allowNow: boolean) => (
    <div style={{ display: "grid", gap: 3 }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: MUTED }}>{label}</span>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1.3fr)", gap: 6 }}>
        <select
          aria-label={`Bulan ${label.toLowerCase()} (boleh kosong)`}
          value={value.month}
          disabled={value.year === NOW}
          onChange={(e) => set({ ...value, month: e.target.value })}
          style={select}
        >
          <option value="">Bulan –</option>
          {MONTHS.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        <select
          aria-label={`Tahun ${label.toLowerCase()}`}
          value={value.year}
          onChange={(e) => set({ month: e.target.value === NOW ? "" : value.month, year: e.target.value })}
          style={{ ...select, fontWeight: main && value.year ? 600 : 400 }}
        >
          <option value="">Tahun –</option>
          {allowNow ? <option value={NOW}>kini</option> : null}
          {years.map((y) => <option key={y} value={y}>{y}</option>)}
        </select>
      </div>
    </div>
  );
  return (
    <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))" }}>
      <input type="hidden" name="pos_period" value={formatPeriod(from, to)} />
      {row("Mulai", from, setFrom, false)}
      {row("Selesai", to, setTo, true)}
    </div>
  );
}
