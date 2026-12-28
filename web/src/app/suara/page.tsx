import Link from "next/link";
import { notFound } from "next/navigation";
import Nav from "@/components/Nav";
import { isCurationHost } from "@/lib/localDb";
import { stage, topicWall } from "@/lib/suara";
import Panggung from "./Panggung";
import css from "./panggung.module.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Apa kata mereka? · Jejak Suara", robots: { index: false } };

function Search({ q }: { q?: string }) {
  return (
    <form action="/suara" method="get" role="search" className={css.search}>
      <label>
        <span className="sr-only">Cari topik lain</span>
        <input type="search" name="q" defaultValue={q} placeholder="Topik lain…" required minLength={2} />
      </label>
      <button type="submit" aria-label="Cari">
        <svg aria-hidden viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2">
          <circle cx="8.5" cy="8.5" r="5.5" /><path d="M13 13l4.5 4.5" strokeLinecap="round" />
        </svg>
      </button>
    </form>
  );
}

export default async function SuaraPage({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  // Prototype: quotes are only in jejak.db, so the deployed site has no such page.
  if (!isCurationHost()) notFound();
  const q = ((await searchParams).q ?? "").trim().slice(0, 80);

  if (!q) {
    const tiles = await topicWall();
    return (
      <div style={{ minHeight: "100vh" }}>
        <Nav active="/suara" />
        <main className={`container-page ${css.wall}`} style={{ maxWidth: 1184 }}>
          <div className={css.wallhead}>
            <h1>Apa kata mereka?</h1>
            <Search />
          </div>
          <ul className={css.tiles}>
            {tiles.map((t) => (
              <li key={t.q}>
                <Link href={`/suara?q=${encodeURIComponent(t.q)}`} className={css.tile}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  {t.image ? <img src={t.image} alt="" className={css.scene} /> : null}
                  <span className={css.label}>{t.label}</span>
                  <span className={css.faces} aria-label={`${t.people} orang bicara`}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    {t.faces.map((f) => <img key={f} src={f} alt="" />)}
                    {t.people > t.faces.length ? <b>+{t.people - t.faces.length}</b> : null}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
          <p className={css.art}>Semua gambar adalah ilustrasi, bukan foto.</p>
        </main>
      </div>
    );
  }

  const s = await stage(q);
  return (
    <div style={{ minHeight: "100vh" }}>
      <Nav active="/suara" crumbs={[{ label: "Semua topik", href: "/suara" }, { label: s.label }]} />
      <main className="container-page" style={{ maxWidth: 1184 }}>
        <header className={css.hero} data-plain={s.image ? undefined : ""}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {s.image ? <img src={s.image} alt="" /> : null}
          <h1>{s.label}</h1>
          <Search />
        </header>
        {s.faces.length ? <Panggung key={q} q={q} stage={s} /> : (
          <p className={css.none}>Belum ada yang tercatat bicara soal ini. <Link href="/suara" className="link">Pilih topik lain</Link></p>
        )}
      </main>
    </div>
  );
}
