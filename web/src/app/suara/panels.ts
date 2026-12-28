/** The comic's geometry: a page cut into slanted panels, and what goes where in one. */
import { dice } from "@/lib/dice";

type Point = [number, number];
/** Corners in reading order: top left, top right, bottom right, bottom left. */
export type Quad = [Point, Point, Point, Point];
/** x = a + b·y for an upright line, y = a + b·x for a level one. */
type Line = [a: number, b: number];

export interface Box { x: number; y: number; w: number; h: number }

const cross = ([a, b]: Line, [c, d]: Line): Point => { const y = (c + d * a) / (1 - d * b); return [a + b * y, y]; };
const shift = ([a, b]: Line, by: number): Line => [a + by, b];

/** Lines that cut `size` into unequal parts, tilted alternately, with the page's straight edges around them. */
function cuts(parts: number, size: number, across: number, tilt: number, roll: () => number): Line[] {
  const share = Array.from({ length: parts }, () => 0.85 + roll() * 0.4), all = share.reduce((a, b) => a + b, 0);
  let sum = 0, way = roll() < 0.5 ? 1 : -1;
  return [[0, 0], ...share.slice(0, -1).map((s): Line => {
    sum += s;
    const drop = way * (0.4 + roll() * 0.6) * tilt;
    way = -way;
    return [(sum / all) * size - drop / 2, drop / across];
  }), [size, 0]];
}

/** How many panels each row holds, or each column: columns read top to bottom, so none sit two by two. */
const SHAPES: Record<number, { cols?: number[][]; rows?: number[][] }> = {
  1: { rows: [[1]] }, 2: { cols: [[1, 1]] },
  3: { cols: [[1, 2], [2, 1], [1, 1, 1]] },
  4: { rows: [[2, 2], [2, 2]], cols: [[1, 1, 2], [2, 1, 1], [1, 2, 1]] },
  5: { rows: [[2, 3], [3, 2]], cols: [[2, 1, 2]] },
};

export function layout(count: number, w: number, h: number, seed: number): Quad[] {
  const roll = dice(seed);
  let rows = Array<number>(count).fill(1), byRow = true;
  if (w > h * 0.95) {
    const s = SHAPES[count], fits = (l: number[]) => w >= 960 || l.length < 3;
    const all = [...(s.rows ?? []).filter((r) => w >= 960 || Math.max(...r) < 3).map((r) => ({ r, byRow: true })), ...(s.cols ?? []).filter(fits).map((r) => ({ r, byRow: false }))];
    const pick = all[Math.floor(roll() * all.length)] ?? { r: rows, byRow: false };
    rows = pick.r; byRow = pick.byRow;
  }
  const gap = w < 600 ? 5 : 7, long = byRow ? h : w, short = byRow ? w : h;
  const bands = cuts(rows.length, long, short, byRow ? Math.min(h * 0.07, (h / rows.length) * 0.13) : w * 0.05, roll);
  return rows.flatMap((n, i) => {
    const inner = cuts(n, short, long / rows.length, byRow ? w * 0.05 : h * 0.07, roll).map(([a, b], k): Line => (
      // Tilted about the middle of its own band, not of the page.
      k === 0 || k === n ? [a, b] : [a - b * ((bands[i][0] + bands[i + 1][0]) / 2 - long / rows.length / 2), b]
    ));
    const start = shift(bands[i], i ? gap : 0), end = shift(bands[i + 1], i < rows.length - 1 ? -gap : 0);
    return Array.from({ length: n }, (_, k): Quad => {
      const from = shift(inner[k], k ? gap : 0), to = shift(inner[k + 1], k < n - 1 ? -gap : 0);
      return byRow ? [cross(from, start), cross(to, start), cross(to, end), cross(from, end)] : [cross(start, from), cross(end, from), cross(end, to), cross(start, to)];
    });
  });
}

export function bounds(q: Quad): Box {
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]), x = Math.min(...xs), y = Math.min(...ys);
  return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
}

/** The upright box that fits inside a panel's slants, in the panel's own coordinates. */
export function inside(q: Quad, by: number): Box {
  const b = bounds(q);
  const x = Math.max(q[0][0], q[3][0]) - b.x + by, y = Math.max(q[0][1], q[1][1]) - b.y + by;
  return { x, y, w: Math.min(q[1][0], q[2][0]) - b.x - by - x, h: Math.min(q[2][1], q[3][1]) - b.y - by - y };
}

export interface Shot { width: number; height: number; x: number; y: number; face: { x: number; y: number; r: number }; /** The picture ends inside the panel, on the side of the words. */ fades?: "left" | "right" }

/** The head's half width, of an avatar's side. */
const HEAD = 0.3;

/** Beside a head, what a bubble and its margins want. */
const SPEECH = 236;

/** Portraits are 640 by 853. */
const TALL = 853 / 640;

/**
 * Where to hold the camera: near enough that the face can stand to one side
 * (or, in an upright panel, high up) and leave room for the words. Where that
 * can't be done with the picture filling the panel, it fills the face's side
 * only and fades into plain paper under the words.
 */
export function frame(panel: Box, [u, v, size]: [number, number, number], side: 1 | -1): Shot {
  const { w, h } = panel, upright = w < h * 0.9, fill = Math.max(w, h / TALL);
  const tx = upright ? w / 2 : side < 0 ? w * 0.24 : w * 0.76, ty = upright ? h * 0.3 : h * 0.5;
  // Wide enough that the picture still reaches the far edge with the face at tx.
  const reach = upright ? fill * 1.1 : Math.max(tx / u, (w - tx) / (1 - u));
  const most = Math.max(fill, Math.min(fill * 2.2, (h * (upright ? 0.8 : 1.6)) / size));
  const width = Math.min(most, Math.max(fill, reach, Math.min(w, h) * 0.5 / size)), height = width * TALL;
  const x = Math.min(0, Math.max(w - width, tx - u * width)), at = x + u * width, r = size * width * HEAD;
  if (!upright && Math.max(at, w - at) - r < Math.max(SPEECH, w * 0.45)) {
    const near = Math.max(h / TALL, Math.min(h * 0.32, w * 0.16) / size / HEAD), half = size * near * HEAD;
    const from = side < 0 ? Math.min(0, half + 14 - u * near) : Math.max(w - near, w - half - 14 - u * near);
    const top = Math.min(0, Math.max(h - near * TALL, ty - v * near * TALL));
    return { width: near, height: near * TALL, x: from, y: top, face: { x: from + u * near, y: top + v * near * TALL, r: half }, fades: side < 0 ? "right" : "left" };
  }
  const y = Math.min(0, Math.max(h - height, ty - v * height));
  return { width, height, x, y, face: { x: at, y: y + v * height, r } };
}

/** The same for the drawn figure of someone with no portrait, which has no edges to keep out of sight. */
export function stand({ w, h }: Box, side: 1 | -1): Shot {
  const upright = w < h * 0.9, r = Math.min(h * 0.24, w * (upright ? 0.24 : 0.14)), width = r / 0.15, height = width * TALL;
  const face = { x: upright ? w / 2 : side < 0 ? w * 0.22 : w * 0.78, y: h * (upright ? 0.28 : 0.44), r };
  return { width, height, x: face.x - width / 2, y: face.y - height * 0.35, face };
}

export type Side = "left" | "right" | "above" | "below";
/** `over`: it had to be laid over the picture, as low as it goes. */
export interface Room { side: Side; box: Box; font: number; width: number; over?: boolean }

/** Where the words go, beside, under or over the face: the largest type, and rather wide than tall. */
export function room(safe: Box, face: Shot["face"], text: string, most: number): Room {
  const reach = 22, right = safe.x + safe.w, foot = safe.y + safe.h;
  const spots: [Side, Box][] = [
    ["right", { ...safe, x: face.x + face.r + reach, w: right - face.x - face.r - reach }],
    ["left", { ...safe, w: face.x - face.r - reach - safe.x }],
    ["below", { ...safe, y: face.y + face.r * 1.25 + reach, h: foot - face.y - face.r * 1.25 - reach }],
    ["above", { ...safe, h: face.y - face.r * 1.25 - reach - safe.y }],
  ];
  const word = Math.max(...text.split(/[\s-]+/).map((w) => w.length));
  const tall = (font: number, w: number) => Math.ceil((text.length * font * 0.56) / (w - 34) + 0.4) * font * 1.3 + font * 2.9 + 28;
  let best: Room | null = null, top = -Infinity;
  for (const [side, box] of spots) {
    for (let font = most; font >= 11.5; font -= 0.5) {
      const wide = [21, 28, 34].map((n) => Math.min(box.w, font * n)).find((x) => x >= word * font * 0.62 + 36 && tall(font, x) <= box.h);
      if (!wide) continue;
      const worth = font + Math.min(wide, 280) / 40;
      if (worth > top) { top = worth; best = { side, box, font, width: wide }; }
      break;
    }
  }
  // Nowhere fits: over the picture's foot, which costs a chest and not a face.
  return best ?? { side: "below", box: safe, font: 13.5, width: safe.w, over: true };
}
