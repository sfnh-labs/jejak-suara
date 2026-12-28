import { isCurationHost } from "@/lib/localDb";
import { quoteContext } from "@/lib/suara";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  const id = Number(new URL(req.url).searchParams.get("id"));
  if (!Number.isInteger(id)) return new Response("Bad request", { status: 400 });
  return Response.json(await quoteContext(id));
}
