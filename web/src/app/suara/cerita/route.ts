import { isCurationHost } from "@/lib/localDb";
import { story } from "@/lib/suara";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  const p = new URL(req.url).searchParams;
  const found = await story((p.get("q") ?? "").slice(0, 80), p.get("tokoh") ?? "");
  return found ? Response.json(found) : new Response("Not found", { status: 404 });
}
