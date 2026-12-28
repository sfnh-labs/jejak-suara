import { isCurationHost } from "@/lib/localDb";
import { comic } from "@/lib/suara";

export const dynamic = "force-dynamic";

/** `acak` is the seed: the same one gives the same comic. `isi`: panels to a page at most. */
export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  const p = new URL(req.url).searchParams;
  const figures = (p.get("tokoh") ?? "").split(",").filter(Boolean).slice(0, 4);
  return Response.json(await comic((p.get("q") ?? "").slice(0, 80), figures, Number(p.get("acak")) || 1, Math.min(5, Math.max(2, Number(p.get("isi")) || 5))));
}
