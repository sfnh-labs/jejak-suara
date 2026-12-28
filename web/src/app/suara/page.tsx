import { Suspense } from "react";
import { notFound } from "next/navigation";
import Nav from "@/components/Nav";
import { isCurationHost } from "@/lib/localDb";
import Suara from "./Suara";

export const dynamic = "force-dynamic";
export const metadata = { title: "Apa kata mereka? · Jejak Suara", robots: { index: false } };

export default function SuaraPage() {
  // Prototype: quotes are only in jejak.db, so the deployed site has no such page.
  if (!isCurationHost()) notFound();
  return (
    <div style={{ minHeight: "100vh" }}>
      <Nav active="/suara" crumbs={[{ label: "Beranda", href: "/" }, { label: "Apa kata mereka?" }]} />
      <div className="container-page" style={{ maxWidth: 1184 }}>
        <Suspense><Suara /></Suspense>
      </div>
    </div>
  );
}
