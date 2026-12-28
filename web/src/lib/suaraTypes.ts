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
