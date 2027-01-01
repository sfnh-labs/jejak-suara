import { isCurationHost } from "@/lib/localDb";
import { stage } from "@/lib/suara";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  return Response.json(await stage((new URL(req.url).searchParams.get("q") ?? "").slice(0, 80)));
}
