import { useCallback, useEffect, useRef } from "react";

interface Body { x: number; y: number; vx: number; vy: number; r: number; vr: number; target: number; leaving: number; phase: number }
export interface Spot { x: number; y: number; r: number }

const GAP = 15;
/** From a speaker's rim to the sheet of their words: the length of its tail. */
const REACH = 25;
/** No speaker is smaller than this while they speak. */
const reach = (w: number) => (w < 600 ? 42 : 58);

type Side = "above" | "below" | "left" | "right";
const within = (v: number, most: number) => Math.min(most - 6, Math.max(6, v));

/** The side of a face where its words stay inside the box and cover the least of the others. */
function place(id: string, b: Body, all: [string, Body][], { tw, th, w, h }: { tw: number; th: number; w: number; h: number }, least: number): Side {
  const r = Math.max(b.target, least) + REACH;
  const spots: [Side, number, number][] = [
    ["above", within(b.x - tw / 2, w - tw), b.y - r - th], ["right", b.x + r, within(b.y - th / 2, h - th)],
    ["left", b.x - r - tw, within(b.y - th / 2, h - th)], ["below", within(b.x - tw / 2, w - tw), b.y + r],
  ];
  const cost = ([, x, y]: [Side, number, number]) => {
    const outside = Math.max(0, -x) + Math.max(0, x + tw - w) + Math.max(0, -y) + Math.max(0, y + th - h);
    return all.reduce((sum, [other, o]) => (other === id || o.leaving ? sum
      : sum + Math.max(0, Math.min(x + tw, o.x + o.r) - Math.max(x, o.x - o.r)) * Math.max(0, Math.min(y + th, o.y + o.r) - Math.max(y, o.y - o.r))), outside * 5000);
  };
  return spots.reduce((best, s) => (cost(s) < cost(best) ? s : best))[0];
}

/**
 * How large a count is drawn, its area following the count; none under `min`.
 * One measure for all `months` of a topic, set so the fullest fits its part of
 * the box: a quiet month then looks quiet beside a loud one.
 */
export function scale(months: number[][], w: number, h: number): (count: number) => number {
  const min = w < 600 ? 25 : 32, top = Math.max(...months.flat(), 1), room = w * h * (w < 600 ? 0.4 : 0.36);
  let lo = min, hi = Math.min(w, h) * 0.36;
  const size = (max: number, v: number) => Math.max(min, max * Math.sqrt(v / top));
  for (let i = 0; i < 14; i++) {
    const mid = (lo + hi) / 2;
    if (months.some((m) => m.reduce((a, v) => a + Math.PI * (size(mid, v) + GAP / 2) ** 2, 0) > room)) hi = mid; else lo = mid;
  }
  return (count) => size(lo, count);
}

/**
 * The floating crowd: every face a body drawn to the middle, pushed off by
 * its neighbours, and free to be dragged and thrown. It writes positions
 * straight to the elements each frame, so React renders only what changes.
 */
export function useCrowd(box: React.RefObject<HTMLElement | null>, paused: boolean, onGone: (id: string) => void) {
  const bodies = useRef(new Map<string, Body>());
  const els = useRef(new Map<string, HTMLElement>());
  const followers = useRef(new Map<string, HTMLElement>());
  const held = useRef<string | null>(null);
  const speaker = useRef<string | null>(null);
  const gone = useRef(onGone);
  useEffect(() => { gone.current = onGone; });

  /** Who is on stage now, and how large. New ones come in from `side`; the rest drift out the other way. */
  const cast = useCallback((want: Map<string, number>, side: 1 | -1) => {
    const el = box.current;
    if (!el) return;
    const w = el.clientWidth, h = el.clientHeight;
    for (const [id, target] of want) {
      const b = bodies.current.get(id);
      if (b) { b.target = target; b.leaving = 0; continue; }
      const seed = Math.random();
      bodies.current.set(id, {
        x: side > 0 ? w + 60 + seed * w * 0.3 : -60 - seed * w * 0.3, y: h * (0.1 + 0.8 * Math.random()),
        vx: 0, vy: 0, r: 8, vr: 0, target, leaving: 0, phase: seed * 6.28,
      });
    }
    for (const [id, b] of bodies.current) if (!want.has(id) && !b.leaving) b.leaving = -side;
  }, [box]);

  useEffect(() => {
    if (paused) return;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let frame = 0, before = performance.now();
    const step = (now: number) => {
      frame = requestAnimationFrame(step);
      const el = box.current;
      if (!el) return;
      const w = el.clientWidth, h = el.clientHeight, f = Math.min(2.5, (now - before) / 16.7);
      before = now;
      const kx = 0.0011 * Math.max(1, h / w), ky = 0.0011 * Math.max(1, w / h);
      const all = [...bodies.current];
      for (const [id, b] of all) {
        // Sizes spring to their target, a little past it and back.
        const want = b.leaving ? 0 : id === speaker.current ? Math.max(b.target, reach(w)) : b.target;
        b.vr = (b.vr + (want - b.r) * 0.05 * f) * 0.78 ** f;
        b.r = Math.max(0, b.r + b.vr * f);
        if (id === held.current) continue;
        if (b.leaving) b.vx += b.leaving * 0.9 * f;
        else {
          const sway = still ? 0 : 0.045;
          b.vx += ((w / 2 - b.x) * kx + Math.sin(now * 0.0007 + b.phase) * sway) * f;
          b.vy += ((h / 2 - b.y) * ky + Math.cos(now * 0.0009 + b.phase * 2) * sway) * f;
        }
        b.vx *= 0.94 ** f; b.vy *= 0.94 ** f;
        b.x += b.vx * f; b.y += b.vy * f;
      }
      for (let pass = 0; pass < 4; pass++) {
        for (let i = 0; i < all.length; i++) {
          const [ia, a] = all[i];
          if (a.leaving || a.r < 4 || ia === held.current) continue;
          for (let j = i + 1; j < all.length; j++) {
            const [ib, b] = all[j];
            if (b.leaving || b.r < 4 || ib === held.current) continue;
            const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 0.01, over = a.r + b.r + GAP - d;
            if (over <= 0) continue;
            const ma = a.r * a.r, mb = b.r * b.r, ux = dx / d, uy = dy / d;
            const pa = (over * mb) / (ma + mb) * 0.5, pb = (over * ma) / (ma + mb) * 0.5;
            a.x -= ux * pa; a.y -= uy * pa; b.x += ux * pb; b.y += uy * pb;
            a.vx -= ux * pa * 0.12; a.vy -= uy * pa * 0.12; b.vx += ux * pb * 0.12; b.vy += uy * pb * 0.12;
          }
          a.x = Math.min(w - a.r - 6, Math.max(a.r + 6, a.x));
          a.y = Math.min(h - a.r - 10, Math.max(a.r + 6, a.y));
        }
      }
      for (const [id, b] of all) {
        if (b.leaving && (b.r < 2 || b.x < -200 || b.x > w + 200)) { bodies.current.delete(id); gone.current(id); continue; }
        const node = els.current.get(id);
        if (node) {
          node.style.width = node.style.height = `${(b.r * 2).toFixed(1)}px`;
          node.style.transform = `translate(${(b.x - b.r).toFixed(1)}px, ${(b.y - b.r).toFixed(1)}px)`;
          node.style.visibility = b.r < 5 ? "hidden" : "visible";
        }
        const talk = followers.current.get(id);
        if (talk) {
          const tw = talk.offsetWidth, th = talk.offsetHeight;
          // It keeps the side it opened on, or it would jump about as they drift.
          const side = (talk.dataset.place ||= place(id, b, all, { tw, th, w, h }, reach(w))) as Side;
          const flat = side === "left" || side === "right";
          const x = side === "left" ? b.x - b.r - REACH - tw : side === "right" ? b.x + b.r + REACH : within(b.x - tw / 2, w - tw);
          const y = side === "above" ? b.y - b.r - REACH - th : side === "below" ? b.y + b.r + REACH : within(b.y - th / 2, h - th);
          // Where the words would leave the box, the speaker moves over for them.
          b.x += (Math.max(0, 6 - x) - Math.max(0, x + tw + 6 - w)) * 0.1 * f;
          b.y += (Math.max(0, 6 - y) - Math.max(0, y + th + 6 - h)) * 0.1 * f;
          talk.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
          // The tail's tip hangs 19px off its middle; this puts the tip at the face's own middle.
          const tail = flat ? Math.min(th - 28, Math.max(28, b.y - y + (side === "right" ? 19 : -19))) : Math.min(tw - 34, Math.max(34, b.x - x + 19));
          talk.style.setProperty(flat ? "--tail-y" : "--tail", `${tail.toFixed(0)}px`);
        }
      }
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [box, paused]);

  const bind = useCallback((map: React.RefObject<Map<string, HTMLElement>>, id: string) => (el: HTMLElement | null) => {
    if (el) map.current.set(id, el); else map.current.delete(id);
  }, []);
  return {
    cast,
    face: useCallback((id: string) => bind(els, id), [bind]),
    follower: useCallback((id: string) => bind(followers, id), [bind]),
    spot: useCallback((id: string): Spot | null => { const b = bodies.current.get(id); return b ? { x: b.x, y: b.y, r: b.r } : null; }, []),
    /** Whoever speaks comes forward: large enough to be seen, however little they say. */
    speak: useCallback((id: string | null) => { speaker.current = id; }, []),
    hold: useCallback((id: string | null) => { held.current = id; }, []),
    /** Put a held face at a point of the box, remembering how fast it moves. */
    drag: useCallback((id: string, x: number, y: number) => {
      const b = bodies.current.get(id);
      if (!b) return;
      b.vx = b.vx * 0.5 + (x - b.x) * 0.5; b.vy = b.vy * 0.5 + (y - b.y) * 0.5;
      b.x = x; b.y = y;
    }, []),
    /** The face under a held one, close enough to be dropped on. */
    under: useCallback((id: string): string | null => {
      const b = bodies.current.get(id);
      if (!b) return null;
      for (const [other, o] of bodies.current) {
        if (other !== id && !o.leaving && o.r > 5 && Math.hypot(o.x - b.x, o.y - b.y) < Math.max(o.r, b.r) * 0.85) return other;
      }
      return null;
    }, []),
  };
}
