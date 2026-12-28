import { isCurationHost } from "@/lib/localDb";
import { detail } from "@/lib/suara";

export const dynamic = "force-dynamic";

export async function GET(req: Request) {
  if (!isCurationHost()) return new Response("Not found", { status: 404 });
  const id = Number(new URL(req.url).searchParams.get("id"));
  const found = Number.isInteger(id) ? await detail(id) : null;
  return found ? Response.json(found) : new Response("Not found", { status: 404 });
}
