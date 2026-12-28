import { formatDate } from "@/lib/design";
import type { SuaraQuote } from "@/lib/suaraTypes";

const SIZE = 1080, PAD = 70, PICTURE = 400;

function wrap(c: CanvasRenderingContext2D, text: string, width: number): string[] {
  const lines: string[] = [];
  let line = "";
  for (const w of text.split(" ")) {
    const next = line ? `${line} ${w}` : w;
    if (line && c.measureText(next).width > width) { lines.push(line); line = w; } else line = next;
  }
  return line ? [...lines, line] : lines;
}

/** The quote whole, beside its speaker's illustration, with who, when and where, as a square PNG: shared where the device can, else downloaded. */
export async function shareImage(q: SuaraQuote, portrait?: string | null): Promise<string> {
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
  const ink = color("--color-ink", "#16130f"), clay = color("--color-clay", "#8b2e1f");
  let left = PAD;
  if (portrait) {
    const img = new Image();
    img.src = portrait;
    await img.decode();
    // Cover the column, the face kept: it sits above the middle.
    const scale = Math.max(PICTURE / img.width, SIZE / img.height);
    const w = PICTURE / scale, h = SIZE / scale;
    c.drawImage(img, (img.width - w) / 2, (img.height - h) * 0.18, w, h, 0, 0, PICTURE, SIZE);
    left = PICTURE + 50;
  }
  c.fillStyle = clay;
  c.fillRect(0, 0, SIZE, 18);
  c.fillStyle = ink;
  const width = SIZE - left - PAD;
  // The largest size at which the whole quote fits: never cut, a cut can change what it says.
  let size = 64, lines: string[] = [];
  for (; size >= 20; size -= 2) {
    c.font = `600 ${size}px ${serif}, Georgia, serif`;
    lines = wrap(c, `“${q.quote}”`, width);
    if (lines.length * size * 1.3 <= 690 && lines.every((l) => c.measureText(l).width <= width)) break;
  }
  if (size < 20) return "Kutipan terlalu panjang untuk gambar";
  lines.forEach((l, i) => c.fillText(l, left, 90 + size + i * size * 1.3));
  c.font = `700 34px ${sans}`;
  c.fillText(q.name, left, SIZE - 190, width);
  c.font = `400 24px ${sans}`;
  c.fillText(wrap(c, q.role, width)[0] ?? "", left, SIZE - 153);
  c.fillStyle = clay;
  c.font = `700 24px ${sans}`;
  c.fillText(`${formatDate(q.date)}${q.outlets[0] ? ` · ${q.outlets[0]}` : ""}`, left, SIZE - 112, width);
  c.fillText("Jejak Suara", left, SIZE - 50);
  if (portrait) {
    c.fillStyle = ink;
    c.font = `400 18px ${sans}`;
    c.textAlign = "right";
    c.fillText("Ilustrasi, bukan foto", SIZE - PAD, SIZE - 50);
  }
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
