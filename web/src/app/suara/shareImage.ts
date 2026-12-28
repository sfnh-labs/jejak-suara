import { formatDate } from "@/lib/design";
import type { SuaraQuote } from "@/lib/suaraTypes";

const SIZE = 1080, PAD = 90;

function wrap(c: CanvasRenderingContext2D, text: string, width: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const w of text.split(" ")) {
    const next = line ? `${line} ${w}` : w;
    if (line && c.measureText(next).width > width) { lines.push(line); line = w; } else line = next;
  }
  return line ? [...lines, line] : lines;
}

/** The quote whole, with who, when and where, as a square PNG: shared where the device can, else downloaded. */
export async function shareImage(q: SuaraQuote): Promise<string> {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = SIZE;
  const c = canvas.getContext("2d")!;
  const page = getComputedStyle(document.documentElement);
  const color = (name: string, or: string) => page.getPropertyValue(name).trim() || or;
  const body = getComputedStyle(document.body);
  const serif = body.getPropertyValue("--font-newsreader").trim() || "Georgia", sans = body.fontFamily;
  await document.fonts.ready;
  c.fillStyle = color("--color-cream", "#f6f2e9");
  c.fillRect(0, 0, SIZE, SIZE);
  c.fillStyle = color("--color-clay", "#8b2e1f");
  c.fillRect(0, 0, SIZE, 18);
  c.fillStyle = color("--color-ink", "#16130f");
  // The largest size at which the whole quote fits: never cut, a cut can change what it says.
  let size = 64, lines: string[] = [];
  for (; size >= 20; size -= 2) {
    c.font = `600 ${size}px ${serif}, Georgia, serif`;
    lines = wrap(c, `“${q.quote}”`, SIZE - 2 * PAD);
    if (lines.length * size * 1.3 <= 650) break;
  }
  if (size < 20) return "Kutipan terlalu panjang untuk gambar";
  lines.forEach((l, i) => c.fillText(l, PAD, PAD + 60 + size + i * size * 1.3));
  c.font = `700 36px ${sans}`;
  c.fillText(q.name, PAD, SIZE - 185);
  c.font = `400 26px ${sans}`;
  wrap(c, q.role, SIZE - 2 * PAD).slice(0, 1).forEach((l) => c.fillText(l, PAD, SIZE - 147));
  c.fillStyle = color("--color-clay", "#8b2e1f");
  c.font = `700 26px ${sans}`;
  c.fillText(`${formatDate(q.date)}${q.outlets[0] ? ` · dikutip ${q.outlets[0]}` : ""}`, PAD, SIZE - 100);
  c.textAlign = "right";
  c.fillText("Jejak Suara", SIZE - PAD, SIZE - 50);
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/png"));
  if (!blob) throw new Error("no image");
  const file = new File([blob], `jejak-suara-${q.figure}-${q.id}.png`, { type: "image/png" });
  if (navigator.canShare?.({ files: [file] })) {
    try { await navigator.share({ files: [file], text: q.url ?? undefined }); return "Dibagikan"; }
    catch (e) { if ((e as Error).name === "AbortError") return ""; }
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = file.name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
  return "Gambar diunduh";
}
