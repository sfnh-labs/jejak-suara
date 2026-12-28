export interface Circle { x: number; y: number; r: number }

/**
 * Circles set close together around the middle, biggest first, inside a
 * width × height box. Area follows the value; none is smaller than `min`, so
 * every one can be tapped.
 */
export function pack(values: number[], width: number, height: number, min: number, gap = 14): Circle[] {
  const top = Math.max(...values, 1);
  // The largest scale that fits, found by halving.
  let lo = min, hi = Math.min(width, height) * 0.42, best: Circle[] | null = null;
  for (let i = 0; i < 12; i++) {
    const max = (lo + hi) / 2;
    const placed = place(values.map((v) => Math.max(min, max * Math.sqrt(v / top))), width, height, gap);
    if (placed) { best = placed; lo = max; } else hi = max;
  }
  return best ?? place(values.map(() => min), width, height * 4, gap) ?? [];
}

function place(radii: number[], width: number, height: number, gap: number): Circle[] | null {
  const out: Circle[] = [];
  const stretch = width / height;
  for (const r of radii) {
    let spot: Circle | null = null;
    // Outwards along a spiral as wide as the box, to the first free place.
    for (let a = 0; a < 400 && !spot; a += 0.12) {
      const d = a * 2.2;
      const x = width / 2 + d * Math.cos(a) * Math.max(1, stretch), y = height / 2 + d * Math.sin(a) * Math.max(1, 1 / stretch);
      if (x - r < 0 || x + r > width || y - r < 0 || y + r > height) continue;
      if (out.every((c) => Math.hypot(c.x - x, c.y - y) >= c.r + r + gap)) spot = { x, y, r };
    }
    if (!spot) return null;
    out.push(spot);
  }
  return out;
}
