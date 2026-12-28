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
  /** Public comments on the news were judged, enough of them to show. */
  judged: boolean;
}

export interface Reaction { score: number; positive: number; neutral: number; negative: number; total: number }

/** One quote and the news it comes from. `reaction` is to that news, never to the quote itself. */
export interface Detail extends SuaraQuote {
  reaction: Reaction | null;
  /** Toward the person the news is about, who need not be the speaker. */
  toward: (Reaction & { name: string }) | null;
  /** Comments collected, also when too few to judge. */
  collected: number;
  /** Share of comments in a coordinated pattern, in percent. */
  coordinated: number;
  comments: { text: string; stance: "positive" | "neutral" | "negative"; likes: number }[];
  summary: string[];
  sources: { source: string; url: string; title: string }[];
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
export interface Face { id: string; name: string; role: string; avatar: string | null; count: number; perMonth: number[]; says: { id: number; text: string; month: number; judged: boolean }[] }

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

/** One speaking panel. `face`: centre x, y and size of the face, as shares of the portrait. */
export interface Turn extends SuaraQuote { event: number; portrait: string | null; face: [number, number, number] | null }

/** A page of the comic: words said near each other in time, and maybe the news they were about. */
export interface ComicPage { turns: Turn[]; scene: { image: string; title: string | null; before: number } | null }
