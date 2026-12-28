"use client";

import { useCallback, useEffect, useRef, type ReactNode } from "react";
import css from "./layar.module.css";

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Where on the screen the tapped thing was: the screen grows out of it and shrinks back. */
export interface Origin { x: number; y: number; r: number }

/** A full-screen dialog over the scene, with its way out. */
export default function Layar({ label, origin, onClose, className, children }: { label: string; origin: Origin | null; onClose: () => void; className?: string; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const from = useRef(origin);
  const circle = useCallback((open: boolean) => {
    const o = from.current ?? { x: window.innerWidth / 2, y: window.innerHeight / 2, r: 0 };
    const all = Math.hypot(Math.max(o.x, window.innerWidth - o.x), Math.max(o.y, window.innerHeight - o.y));
    const small = `circle(${o.r}px at ${o.x}px ${o.y}px)`, big = `circle(${all}px at ${o.x}px ${o.y}px)`;
    return dialog.current!.animate({ clipPath: open ? [small, big] : [big, small] },
      { duration: calm() ? 0 : open ? 520 : 340, easing: "cubic-bezier(0.6, 0, 0.2, 1)", fill: "both" });
  }, []);
  useEffect(() => {
    const d = dialog.current!;
    if (d.open) return;
    d.showModal();
    d.focus();
    circle(true);
  }, [circle]);
  const close = () => { circle(false).onfinish = onClose; };
  return (
    <dialog ref={dialog} tabIndex={-1} className={`${css.dialog} ${className ?? ""}`} aria-label={label} onCancel={(e) => { e.preventDefault(); close(); }}>
      {children}
      <button type="button" className={css.close} aria-label="Tutup" onClick={close}>
        <svg aria-hidden viewBox="0 0 24 24" width="22" height="22" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round"><path d="M5 5l14 14M19 5L5 19" /></svg>
      </button>
    </dialog>
  );
}
