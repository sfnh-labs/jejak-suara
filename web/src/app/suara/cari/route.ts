import { isGroupId } from "@/lib/groups";
import { isCurationHost } from "@/lib/localDb";
import { searchQuotes } from "@/lib/suara";

export const dynamic = "force-dynamic";

const month = (v: string | null) => (v && /^\d{4}-\d{2}$/.test(v) ? v : null);

export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  const p = new URL(req.url).searchParams;
  const group = p.get("grup") ?? undefined;
  return Response.json(await searchQuotes({
    q: (p.get("q") ?? "").slice(0, 80),
    figures: (p.get("tokoh") ?? "").split(",").filter(Boolean).slice(0, 3),
    from: month(p.get("dari")), to: month(p.get("sampai")),
    group: isGroupId(group) ? group : null,
    wide: p.get("luas") === "1", oldest: p.get("urut") === "lama",
    offset: Math.max(0, Math.floor(Number(p.get("mulai"))) || 0),
  }));
}
