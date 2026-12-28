export interface SuaraQuote {
  id: number;
  quote: string;
  figure: string;
  name: string;
  role: string;
  avatar: string | null;
  date: string;
  /** YYYY-MM, in WIB. */
  month: string;
  title: string;
  url: string | null;
  /** Outlets that carried these words, first to last. */
  outlets: string[];
  record: string | null;
}

export interface SuaraSpeaker { id: string; name: string; role: string; avatar: string | null; count: number }

export interface SuaraResult {
  phrases: string[];
  total: number;
  months: { month: string; count: number }[];
  speakers: SuaraSpeaker[];
  quotes: SuaraQuote[];
  /** One figure picked: their first and latest quote. */
  ends: [SuaraQuote, SuaraQuote] | null;
  /** Several picked: each one's quotes, for the columns. */
  perFigure: Record<string, SuaraQuote[]>;
}

/** `says`: short quotes for passing by, each with its place in the stage's `months`. */
export interface Face { id: string; name: string; role: string; avatar: string | null; count: number; perMonth: number[]; says: { text: string; month: number }[] }

export interface Stage {
  q: string;
  label: string;
  image: string | null;
  total: number;
  months: string[];
  perMonth: number[];
  faces: Face[];
  /** People beyond the ones shown. */
  others: number;
}

export interface Story {
  id: string;
  name: string;
  role: string;
  avatar: string | null;
  portrait: string | null;
  /** All their quotes on the topic; `quotes` is a selection. */
  total: number;
  phrases: string[];
  quotes: SuaraQuote[];
}
