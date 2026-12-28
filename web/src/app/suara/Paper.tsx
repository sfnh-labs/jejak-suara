import css from "./paper.module.css";

/**
 * The sheet a quote is printed on: washi, a carved ink line, a tail and a
 * block shadow, behind the text of a positioned parent. The filter roughens
 * the sheet alone, never the words.
 */
export function Paper({ tail }: { tail?: "up" | "down" | "left" }) {
  return (
    <span aria-hidden className={css.paper} data-tail={tail}>
      {tail ? (
        <svg className={css.tail} viewBox="0 0 40 34" width="40" height="34">
          <path d="M5 0C9 12 8 23 1 32C17 28 30 16 35 0" fill="var(--sheet)" />
          <path d="M5 1C9 12 8 23 1 32C17 28 30 16 35 1" fill="none" stroke="var(--color-ink)" strokeWidth="3" strokeLinejoin="round" />
        </svg>
      ) : null}
    </span>
  );
}

/** The date, as the seal pressed on a print. */
export function Seal({ month, year, iso }: { month: string; year: number; iso: string }) {
  return <time dateTime={iso} className={css.seal}><b>{month}</b> <span>{year}</span></time>;
}

/** The filters both use, once per page. */
export function PaperFilters() {
  return (
    <svg aria-hidden width="0" height="0" style={{ position: "absolute" }}>
      <filter id="carved" x="-5%" y="-10%" width="110%" height="120%">
        <feTurbulence type="fractalNoise" baseFrequency="0.028" numOctaves="2" seed="7" result="n" />
        <feDisplacementMap in="SourceGraphic" in2="n" scale="7" xChannelSelector="R" yChannelSelector="G" />
      </filter>
      {/* A seal's ink takes unevenly: rough at the edge, thin in specks. */}
      <filter id="pressed" x="-10%" y="-10%" width="120%" height="120%">
        <feTurbulence type="fractalNoise" baseFrequency="0.09" numOctaves="2" seed="3" result="n" />
        <feDisplacementMap in="SourceGraphic" in2="n" scale="4" xChannelSelector="R" yChannelSelector="G" result="d" />
        <feTurbulence type="fractalNoise" baseFrequency="0.55" numOctaves="1" seed="11" />
        <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  -9 0 0 0 6.6" result="specks" />
        <feComposite in="d" in2="specks" operator="in" />
      </filter>
    </svg>
  );
}
