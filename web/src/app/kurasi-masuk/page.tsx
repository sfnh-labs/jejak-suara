import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { isCurationHost } from "@/lib/localDb";
import { safeNext } from "@/lib/kurasiPassword";
import { masuk } from "./actions";

export const metadata: Metadata = { title: "Masuk · Meja kurasi" };

/** The /kurasi password, asked once per device (lib/kurasiPassword). */
export default async function KurasiMasuk({ searchParams }: { searchParams: Promise<{ next?: string; salah?: string }> }) {
  if (!isCurationHost()) notFound();
  const { next, salah } = await searchParams;
  return (
    <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 16, background: "var(--color-cream)" }}>
      <form action={masuk} style={{ width: "100%", maxWidth: 360, display: "grid", gap: 12, fontFamily: "var(--font-sans)", color: "var(--color-ink)" }}>
        <h1 style={{ fontFamily: "var(--font-serif)", fontSize: 32, margin: 0 }}>Meja kurasi</h1>
        <input type="hidden" name="next" value={safeNext(next)} />
        <label style={{ display: "grid", gap: 6, fontSize: 15 }}>
          Kata sandi
          <input
            type="password"
            name="password"
            required
            autoFocus
            autoComplete="current-password"
            style={{ fontSize: 17, padding: "10px 12px", border: "1px solid var(--color-parchment-dark)", borderRadius: 6, background: "#fff", color: "var(--color-ink)" }}
          />
        </label>
        {salah ? <p role="alert" style={{ margin: 0, color: "var(--color-warn)", fontSize: 14 }}>Kata sandinya salah.</p> : null}
        <button
          type="submit"
          style={{ fontSize: 16, fontWeight: 600, padding: "10px 12px", border: 0, borderRadius: 6, background: "var(--color-clay)", color: "#fff", cursor: "pointer" }}
        >
          Masuk
        </button>
      </form>
    </main>
  );
}
