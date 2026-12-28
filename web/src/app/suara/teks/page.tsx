import { Suspense } from "react";
import { notFound } from "next/navigation";
import Nav from "@/components/Nav";
import { isCurationHost } from "@/lib/localDb";
import Suara from "./Suara";

export const dynamic = "force-dynamic";
export const metadata = { title: "Semua ucapan · Jejak Suara", robots: { index: false } };

/** Every quote as text, with filters: the reading room behind /suara. */
export default function SemuaUcapan() {
  if (!isCurationHost()) notFound();
  return (
    <div style={{ minHeight: "100vh" }}>
      <Nav active="/suara" crumbs={[{ label: "Apa kata mereka?", href: "/suara" }, { label: "Semua ucapan" }]} />
      <div className="container-page" style={{ maxWidth: 1184 }}>
        <Suspense><Suara /></Suspense>
      </div>
    </div>
  );
}
