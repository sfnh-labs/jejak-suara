import { Suspense } from "react";
import { isCurationHost } from "@/lib/localDb";
import { deck, stage } from "@/lib/suara";
import Panggung from "./suara/Panggung";
import Terbaru from "./terbaru/Terbaru";

export const dynamic = "force-dynamic";

/** "Apa kata mereka?". Quotes are only in jejak.db, so a server without it opens on the newest records. */
export default async function Beranda({ searchParams }: { searchParams: Promise<{ q?: string | string[] }> }) {
  if (!isCurationHost()) return <Terbaru active="/" />;
  const topics = (await deck()).filter((t) => t.total);
  const q = [(await searchParams).q ?? ""].flat()[0].trim().slice(0, 80);
  if (q && !topics.some((t) => t.q.toLowerCase() === q.toLowerCase())) {
    const own = await stage(q);
    if (own.total) topics.unshift(own);
  }
  if (!topics.length) return <Terbaru active="/" />;
  return <Suspense><Panggung initial={topics} /></Suspense>;
}
