import { Suspense } from "react";
import { notFound } from "next/navigation";
import { isCurationHost } from "@/lib/localDb";
import { deck, stage } from "@/lib/suara";
import Panggung from "./Panggung";

export const dynamic = "force-dynamic";
export const metadata = { title: "Apa kata mereka? · Jejak Suara", robots: { index: false } };

export default async function SuaraPage({ searchParams }: { searchParams: Promise<{ q?: string }> }) {
  // Prototype: quotes are only in jejak.db, so the deployed site has no such page.
  if (!isCurationHost()) notFound();
  const q = ((await searchParams).q ?? "").trim().slice(0, 80);
  const topics = await deck();
  if (q && !topics.some((t) => t.q.toLowerCase() === q.toLowerCase())) {
    const own = await stage(q);
    if (own.total) topics.unshift(own);
  }
  return <Suspense><Panggung initial={topics} /></Suspense>;
}
