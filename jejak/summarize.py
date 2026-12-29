"""Stage 3 — Summarize an event, grounded in its sources.

This is the legally load-bearing stage. We do NOT let the model write in its own
voice from memory. Instead we hand it the actual articles as citable documents,
so every sentence it produces is tied back to a specific source.

Written with inline citation markers [Sumber N] by Claude (Sonnet, through
the local Claude Code subscription), or by the local Ollama model when Claude
can't answer: see jejak/llm.py.

Settings (and jejak/llm.py's):
  - OLLAMA_MODEL    (default: qwen2.5:7b)
  - OLLAMA_BASE_URL (default: http://localhost:11434)
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime, timezone

from . import failures, llm

OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")

_GROUNDING = """Hard rules:
- Report what outlets reported; do not assert anything as established fact in
  your own voice. Use ONLY information present in the documents. Never add
  context, motive, or conclusions from outside knowledge. If sources disagree,
  say so plainly.
- Neutral register. No characterisation, no adjectives of judgement, no
  speculation about intent or guilt.
- Write in Indonesian (Bahasa Indonesia), matching the sources.
- Every bullet ends with its citation marker [Sumber N]. 3-6 bullets. No
  introductory paragraph, no closing sentence — just the bullets."""

# There is no fixed list of event types in code — see _existing_categories().
# A closed list forced every figure into a politics-shaped vocabulary (Pidato,
# Pelantikan, Pemilu, ...), so a lecturer's or an executive's record had almost
# nothing to match and fell into "other". The model instead sees the tags
# already in use and is asked to reuse one when it genuinely fits, or coin a
# short new one when it doesn't — the taxonomy grows from what the archive
# actually contains, for any kind of public figure.
_KATEGORI_RULES = """- KATEGORI names the general TYPE of act or event, in 1-3 words, Title
  Case, no punctuation — e.g. "Pernyataan", "Kunjungan Kerja", "Peresmian",
  "Kebakaran". It is not a summary of what happened, only what kind of thing
  it is.
- If one of the "Kategori yang sudah dipakai" listed below genuinely fits,
  copy it back exactly, spelling included. Only coin a new one when none of
  them fit — do not invent a near-duplicate of one that already does
  ("Kunjungan Resmi" when "Kunjungan Kerja" is offered and fits)."""

# Peristiwa: an event belonging to nobody. Outlet framing is correct here — the
# archive is reporting that something was widely reported.
SYSTEM_PERISTIWA = f"""You are an editorial assistant for a public accountability archive.
You write neutral, factual, NON-DEFAMATORY summaries of a single news event,
grounded ONLY in the provided source documents.

{_GROUNDING}
- Prefer "Menurut [outlet], ..." / "[Outlet] melaporkan ...".
{_KATEGORI_RULES}

The bullets sit directly under the JUDUL, so they must not repeat it:
- Do NOT open with the JUDUL, word for word or reworded. The first bullet
  adds what the JUDUL leaves out — who, where, when, how much, why.
- Every bullet carries at least one fact the JUDUL does not.

Output format, exactly:
JUDUL: <a plain factual clause naming what happened, 4-12 words>
KATEGORI: <type of event, 1-3 words>
---
- <bullet> [Sumber 1]
"""

# Record: one person's own trace. The archive exists to record what a figure
# said and did, so the figure is the grammatical subject throughout and the
# entry is written as a ledger line, not as a story about them.
SYSTEM_RECORD = f"""You are an editorial assistant for a public accountability archive
that keeps a per-person track record — a ledger of what one public figure
themselves said and did. You are writing ONE entry in {{name}}'s ledger,
grounded ONLY in the provided source documents.

{_GROUNDING}
- {{name}} is the subject of every bullet. Write what {{name}} said, did,
  decided, attended, or claimed. Facts about other people, background context,
  and an outlet's own framing do not belong in this ledger — omit them.
- When {{name}} is quoted, keep the substance of the quote; that utterance is
  the whole point of the entry.
- If the documents contain nothing {{name}} personally said or did, the JUDUL
  is exactly "Tidak tercatat berucap atau bertindak", with a single bullet
  saying so and nothing else.

The JUDUL is a ledger heading, NOT a news headline:
- Start with a verb describing {{name}}'s own act: "Menolak ...", "Menyatakan ...",
  "Menandatangani ...", "Menghadiri ...", "Menguji ...".
- Do NOT write {{name}}'s name in it — the ledger already belongs to them.
- Do NOT copy the source headline. Ignore capitalisation, emoji, exclamation
  marks, and teaser phrasing in the sources; those are the outlet's voice.
- 4-10 words, sentence case, no quotation marks, no question marks, no
  trailing punctuation.
{_KATEGORI_RULES}
- KATEGORI describes {{name}}'s act itself (e.g. "Pernyataan", "Kunjungan
  Kerja"), never {{name}}'s job title or field.

The bullets sit directly under the JUDUL, so they must not repeat it:
- Do NOT open with the JUDUL, word for word or reworded. With JUDUL
  "Menandatangani peraturan daerah", the bullet "Menandatangani peraturan
  daerah tentang pemberdayaan desa" is wrong; write "Peraturan itu mengatur
  pemberdayaan masyarakat dan desa" instead.
- Every bullet carries at least one fact the JUDUL does not — what exactly,
  where, when, how much, why, or what {{name}} said.

Output format, exactly:
JUDUL: <verb phrase>
KATEGORI: <type of act, 1-3 words>
---
- <bullet> [Sumber 1]
"""


def _ollama_chat(messages: list[dict]) -> dict:
    """Call the Ollama chat API and return the parsed response body."""
    url = f"{OLLAMA_BASE_URL}/api/chat"
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {"num_predict": 1024},
    }).encode()
    req = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Ollama API error: {e.code} {e.reason}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Ollama not reachable at {OLLAMA_BASE_URL}. "
            f"Is ollama serve running? ({e.reason})"
        ) from e


_CITE_RE = re.compile(r"\s*\[Sumber[^\]]*\]")


def merge_repeated_bullets(text: str) -> str:
    """One bullet per fact.

    Given near-identical articles the model writes the same line once per
    source ("- … pesan rahasia [Sumber 1]", "- … [Sumber 2]"). The repeats fold
    into the first, their citations appended to it; other lines are untouched.
    """
    out: list[str] = []
    seen: dict[str, int] = {}
    for line in text.splitlines():
        m = re.match(r"^(\s*[-*•]\s+)(.*)$", line)
        if not m:
            out.append(line)
            continue
        body = m.group(2)
        key = " ".join(_CITE_RE.sub("", body).rstrip(" .").split()).lower()
        cites = [c.strip() for c in _CITE_RE.findall(body)]
        if key and key in seen:
            i = seen[key]
            have = _CITE_RE.findall(out[i])
            extra = [c for c in cites if c not in [h.strip() for h in have]]
            if extra:
                out[i] = out[i].rstrip() + " " + " ".join(extra)
            continue
        seen[key] = len(out)
        out.append(line)
    return "\n".join(out)


def _format_articles(articles: list[sqlite3.Row]) -> str:
    """Format articles as numbered text blocks for Ollama."""
    blocks = []
    for i, a in enumerate(articles, 1):
        body = a["title"]
        # A derived article (jejak/actors.py) keeps the headline of the article
        # it came from, which names someone else; the model gets the passage.
        if "derived_from" in a.keys() and a["derived_from"]:
            body = "Petikan dari liputan tentang hal lain"
        full = a["body"] if "body" in a.keys() else None
        if full:
            body += "\n\n" + full
        elif a["summary"]:
            body += "\n\n" + a["summary"]
        source = f"{a['source']} — {a['published_at'] or 'tanggal tidak diketahui'}"
        blocks.append(f"[Sumber {i}]: {source}\n\n{body}")
    return "\n\n---\n\n".join(blocks)


_PROMPT_PERISTIWA = (
    "Tuliskan JUDUL, KATEGORI, lalu ringkasan netral peristiwa di atas dalam "
    "format poin-poin. Setiap poin satu fakta kunci, diakhiri [Sumber 1], "
    "[Sumber 2], dan seterusnya. Jika hanya satu sumber yang melaporkannya, "
    "nyatakan bahwa peristiwa ini belum terkonfirmasi oleh media lain. "
    "Jangan gunakan paragraf pembuka atau penutup. "
    "Poin-poin tidak boleh mengulang JUDUL, baik kata per kata maupun dengan "
    "kata lain; setiap poin menambah fakta yang belum ada di JUDUL.\n\n"
    "{categories}"
    "Ikuti kerangka ini persis, termasuk kata JUDUL, KATEGORI, dan garis ---. "
    "Ganti bagian di dalam < > dengan isi dari dokumen:\n"
    "JUDUL: <apa yang terjadi, 4-12 kata>\n"
    "KATEGORI: <jenis peristiwa, 1-3 kata>\n"
    "---\n"
    "- <fakta kunci> [Sumber 1]\n"
    "- <fakta kunci> [Sumber 2]"
)

_PROMPT_RECORD = (
    "Tuliskan satu entri rekam jejak untuk {name} berdasarkan dokumen di atas. "
    "JUDUL harus diawali kata kerja yang menggambarkan perbuatan atau ucapan "
    "{name} sendiri, tanpa menyebut namanya, dan tidak menyalin judul berita. "
    "Setiap poin menjadikan {name} sebagai subjek dan diakhiri [Sumber 1], "
    "[Sumber 2], dan seterusnya. Abaikan bagian dokumen yang bukan tentang "
    "perbuatan atau ucapan {name}. "
    "Jangan gunakan paragraf pembuka atau penutup. "
    "Poin-poin tidak boleh mengulang JUDUL, baik kata per kata maupun dengan "
    "kata lain; setiap poin menambah fakta yang belum ada di JUDUL. "
    "Setiap poin ditulis pada baris sendiri dan diawali tanda '- '.\n\n"
    "{categories}"
    "Ikuti kerangka ini persis, termasuk kata JUDUL, KATEGORI, dan garis ---. "
    "Bagian di dalam < > adalah tempat isian, bukan contoh jawaban — "
    "isi seluruhnya dari dokumen di atas:\n"
    "JUDUL: <kata kerja + objek, 4-10 kata>\n"
    "KATEGORI: <jenis perbuatan {name}, 1-3 kata>\n"
    "---\n"
    "- <perbuatan atau ucapan {name}> [Sumber 1]\n"
    "- <perbuatan atau ucapan {name}> [Sumber 2]"
)

_NO_CATEGORIES_YET = "Belum ada kategori yang dipakai — silakan buat kategori pertama.\n\n"

# The model is asked for "JUDUL: ... \n---\n bullets" rather than JSON: qwen2.5
# returns malformed JSON often enough that a strict parser drops good output,
# whereas a missing JUDUL line here degrades to the source headline.
_JUDUL_RE = re.compile(r"^\s*(?:\*\*)?JUDUL(?:\*\*)?\s*:\s*(.+?)\s*$", re.M)
_KATEGORI_RE = re.compile(r"^\s*(?:\*\*)?KATEGORI(?:\*\*)?\s*:\s*(.+?)\s*$", re.M)
_SEPARATOR_RE = re.compile(r"^\s*-{3,}\s*$", re.M)
# Leading list markers and bold wrappers the model adds to the title itself.
_TITLE_NOISE_RE = re.compile(r'^[\s"“”\'*\-–—]+|[\s"“”\'*.:;]+$')
# A citation marker copied from the bullets into the heading ("Menyatakan
# senjata nuklir [Sumber 1]"), with the comma that joins a run of them.
_TITLE_CITATION_RE = re.compile(r"\s*\[\s*Sumber\s*\d+\s*\]\s*,?", re.I)
# Sentinel words the model sometimes uses for "no real category" — treated the
# same as no category at all, so a keyword-inferred fallback isn't replaced by
# an equally uninformative dynamic one.
_VAGUE_CATEGORIES = {"lain-lain", "lainnya", "other", "umum", "berita", "peristiwa"}


def _extract_category(text: str) -> str | None:
    """Pull the KATEGORI line out of a raw model response, if present.

    Independent of `_split_title`: the KATEGORI line sits between JUDUL and the
    `---` separator, which `_split_title` already discards as part of the
    pre-separator header block, so this can search the untouched raw text
    without the two extractions interfering with each other.
    """
    m = _KATEGORI_RE.search(text)
    if not m:
        return None
    # The model sometimes writes the separator onto the category line itself
    # ("KATEGORI: Penyelidikan---"), which otherwise ends up as the stored
    # event_type and prints on the chip verbatim.
    cat = _TITLE_NOISE_RE.sub("", m.group(1).rstrip("-–— "))
    if not cat or "<" in cat or ">" in cat or len(cat) > 40:
        return None
    # A single tag, not a list of candidates the model couldn't choose between
    # ("Pernyataan, Kebijakan"). One category per event is the point — a
    # compound answer here means picking neither and falling back instead.
    if re.search(r",| / | dan | atau ", cat):
        return None
    if cat.lower() in _VAGUE_CATEGORIES:
        return None
    return cat[0].upper() + cat[1:] if cat[0].islower() else cat


def _existing_categories(conn: sqlite3.Connection, limit: int = 40) -> list[str]:
    """The event types already in use, most common first.

    This is the entire taxonomy — there is no fixed list in code. Handing it to
    the model as a menu it can reuse keeps near-duplicate tags ("Kunjungan" vs
    "Kunjungan Kerja") from accumulating one per event; a brand new kind of act
    still gets a brand new tag when nothing on the list fits.
    """
    rows = conn.execute(
        """SELECT event_type, count(*) n FROM events
            WHERE event_type IS NOT NULL AND event_type != ''
              AND lower(event_type) != 'other'
            GROUP BY event_type ORDER BY n DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [r["event_type"] for r in rows]


def _format_categories(categories: list[str]) -> str:
    if not categories:
        return _NO_CATEGORIES_YET
    return "Kategori yang sudah dipakai: " + ", ".join(categories) + ".\n\n"


def clean_title(title: str) -> str:
    """A generated heading without citation markers or surrounding punctuation."""
    return _TITLE_NOISE_RE.sub("", _TITLE_CITATION_RE.sub(" ", title)).strip()


def _split_title(text: str) -> tuple[str | None, str]:
    """Separate the generated heading from the bullet body.

    Returns (title, body). A missing or empty heading yields (None, text) so the
    caller can fall back to the source headline rather than publish a blank.

    The label is optional because the model frequently drops it and simply
    writes the heading as the first line — which is still the heading, so
    discarding it would throw away good output over formatting. Anything that
    looks like a bullet, or is too long to be a heading, is left in the body.
    """
    m = _JUDUL_RE.search(text)
    if m:
        title = clean_title(m.group(1))
        body = text[m.end():]
    else:
        head, sep, rest = text.strip().partition("\n")
        head = head.strip()
        if not head or head.startswith(("-", "*", "•")) or len(head) > 120:
            return None, text.strip()
        title = clean_title(head)
        body = rest

    divider = _SEPARATOR_RE.search(body)
    if divider:
        body = body[divider.end():]
    # The divider is what normally cuts the header off. When the model omits it,
    # or writes it glued to the category ("KATEGORI: Penyelidikan---"), the cut
    # above misses and the header line stays at the top of the summary — where
    # it reads as the first fact about the event. Drop it either way.
    # (`lstrip("-")` would eat the first bullet's own marker, so the leftover
    # separator is matched as a whole line instead.)
    body = _KATEGORI_RE.sub("", body)
    body = re.sub(r"\A(?:\s*-{3,}\s*$)+", "", body, flags=re.M)
    # A one- or two-word heading ("Menyatakan:") says nothing; the source
    # headline, teaser voice and all, is at least informative. Reject it and let
    # the caller fall back. Angle brackets mean the model echoed the format
    # skeleton instead of filling it in, and a divider inside the heading means
    # it ran several lines together ("Pidato--- [Sumber 1], Pidato---").
    if len(title.split()) < 3 or "<" in title or ">" in title or "---" in title:
        return None, text.strip()
    return (title or None), body.strip()


# Record about a figure rather than by them: coverage that concerns the
# figure without being their own act — a confidant arrested, their ministry
# investigated. Chosen by a curator in /kurasi (events.framing = 'about'),
# because the ledger framing above would otherwise make the model invent an
# act for them ("Menolak penyitaan..." when they did nothing).
SYSTEM_RECORD_ABOUT = f"""You are an editorial assistant for a public accountability archive
that keeps a per-person record of {{name}}. This entry is coverage ABOUT
{{name}} — something reported that concerns them — not something {{name}}
said or did. Write it grounded ONLY in the provided source documents.

{_GROUNDING}
- Do NOT make {{name}} the actor. Never write that {{name}} said, did,
  refused, approved or knew anything the documents do not explicitly say
  {{name}} personally said or did.
- Say plainly who acted (e.g. KPK, a court, a ministry) and how the reporting
  connects the matter to {{name}}, in the documents' own terms.

The JUDUL names what happened, from {{name}}'s page's point of view:
- Do NOT write {{name}}'s name in it. Refer to people by their relation when
  the documents give it ("orang kepercayaannya", "kementeriannya").
- Not a verb of {{name}}'s own act. 4-10 words, sentence case, no quotation
  marks, no question marks, no trailing punctuation.
{_KATEGORI_RULES}

The bullets must not repeat the JUDUL; each adds a fact it leaves out.

Output format, exactly:
JUDUL: <what happened>
KATEGORI: <type of event, 1-3 words>
---
- <bullet> [Sumber 1]
"""

_PROMPT_RECORD_ABOUT = (
    "Tuliskan satu entri tentang liputan yang menyangkut {name} berdasarkan "
    "dokumen di atas. {name} BUKAN pelakunya: jangan menulis bahwa {name} "
    "melakukan atau mengatakan sesuatu yang tidak tertulis di dokumen. "
    "Sebutkan siapa yang bertindak dan bagaimana liputan mengaitkannya dengan "
    "{name}. Setiap poin diakhiri [Sumber 1], [Sumber 2], dan seterusnya, "
    "ditulis pada baris sendiri dan diawali tanda '- '.\n\n"
    "{categories}"
    "Ikuti kerangka ini persis, termasuk kata JUDUL, KATEGORI, dan garis ---:\n"
    "JUDUL: <apa yang terjadi, tanpa nama {name}, 4-10 kata>\n"
    "KATEGORI: <jenis peristiwa, 1-3 kata>\n"
    "---\n"
    "- <fakta> [Sumber 1]"
)

# A curator's correction of an earlier draft, from /kurasi's rework requests.
_CORRECTION = (
    "\n\nCATATAN KURATOR — koreksi atas draf sebelumnya, wajib diikuti:\n"
    "{note}\n\n"
    "Draf sebelumnya, yang dikoreksi (jangan ulangi kesalahannya):\n"
    "JUDUL: {title}\n{summary}\n\n"
    "Catatan ini mengoreksi pembingkaian dan ketelitian saja. Semua isi tetap "
    "harus berasal dari dokumen di atas; jangan menambahkan fakta dari catatan "
    "yang tidak tertulis di dokumen."
)


def _lessons_block(examples: list[dict]) -> str:
    """The curator's past corrections of similar entries (jejak/kurasi.py), as
    worked examples: what was wrong, why, and what they accepted."""
    parts = ["\n\nCONTOH KOREKSI KURATOR pada entri serupa. Pelajari kesalahannya; "
             "jangan salin isinya, karena dokumennya berbeda:"]
    for i, ex in enumerate(examples, 1):
        parts.append(f"\n[Contoh {i}]\nDraf yang keliru:\n{ex['wrong']}\n"
                     f"Catatan kurator: {ex['note'] or '-'}\nVersi yang diterima:\n{ex['right']}")
    return "\n".join(parts)


def summarize_grounded(
    articles: list[sqlite3.Row],
    figure_name: str | None = None,
    existing_categories: list[str] | None = None,
    framing: str | None = None,
    note: str | None = None,
    previous: tuple[str | None, str | None] | None = None,
    examples: list[dict] | None = None,
) -> tuple[str | None, str | None, str, list[dict], str]:
    """Summarize the articles with inline citation markers (jejak/llm.py picks the model).

    `figure_name` switches the entry from event framing to ledger framing: a
    record is one person's own trace, so it is written with them as the subject
    and headed by what they did, not by what an outlet called it.

    `existing_categories` is the open-vocabulary tag menu — see
    `_existing_categories` — offered so the model reuses a fitting tag instead
    of minting a near-duplicate of one that already exists.

    Returns (generated_title, generated_category, summary_text, citations,
    model), the model as "claude/<id>" or "ollama/<name>".
    """
    formatted = _format_articles(articles)
    categories = _format_categories(existing_categories or [])
    if figure_name and framing == "about":
        system = SYSTEM_RECORD_ABOUT.format(name=figure_name)
        prompt = _PROMPT_RECORD_ABOUT.format(name=figure_name, categories=categories)
    elif figure_name:
        system = SYSTEM_RECORD.format(name=figure_name)
        prompt = _PROMPT_RECORD.format(name=figure_name, categories=categories)
    else:
        system = SYSTEM_PERISTIWA
        prompt = _PROMPT_PERISTIWA.format(categories=categories)
    if examples:
        prompt += _lessons_block(examples)
    if note:
        prev_title, prev_summary = previous or (None, None)
        prompt += _CORRECTION.format(note=note.strip(), title=prev_title or "-",
                                     summary=prev_summary or "-")
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"{formatted}\n\n{prompt}"},
    ]
    result = llm.chat(messages, _ollama_chat, f"ollama/{OLLAMA_MODEL}")
    raw = result.get("message", {}).get("content", "").strip()
    title, text = _split_title(raw)
    text = merge_repeated_bullets(text)
    category = _extract_category(raw)

    citations: list[dict] = []
    for m in re.finditer(r'\[Sumber (\d+)\]', text):
        idx = int(m.group(1)) - 1
        if 0 <= idx < len(articles):
            a = articles[idx]
            citations.append({
                "cited_text": m.group(0),
                "document_index": idx,
                "document_title": (
                    f"{a['source']} — {a['published_at'] or 'tanggal tidak diketahui'}"
                ),
            })

    return title, category, text, citations, result["model"]


def draft_event(
    conn: sqlite3.Connection,
    event_id: int,
    *,
    kind: str | None = None,
    figure_id: str | None = None,
    framing: str | None = None,
    note: str | None = None,
    examples: list[dict] | None = None,
) -> dict:
    """Write a grounded entry for one event without storing it.

    The overrides are a curator's rework (scripts/kurasi_ops.py): the entry as
    it would read with another kind, figure or framing, and with their note
    correcting the current draft. Left out, each is the event's own.
    """
    articles = conn.execute(
        # The web numbers sources in this same order to link each [Sumber N]
        # to its article (web/src/lib/data.ts), so keep the two in step. The id
        # breaks ties between articles published at the same moment.
        "SELECT source, url, title, summary, body, published_at, derived_from "
        "FROM articles WHERE event_id = ? ORDER BY published_at, id",
        (event_id,),
    ).fetchall()
    if not articles:
        raise ValueError(f"event {event_id} has no articles")

    ev = conn.execute(
        """SELECT e.kind, e.status, e.figure_id, e.framing, e.title, s.summary_text
             FROM events e LEFT JOIN event_summaries s ON s.event_id = e.id
            WHERE e.id = ?""",
        (event_id,),
    ).fetchone()
    if ev is None:
        raise ValueError(f"no event {event_id}")
    kind = kind or ev["kind"]
    figure_id = figure_id if figure_id is not None else ev["figure_id"]
    framing = framing if framing is not None else ev["framing"]
    figure_name = None
    if kind == "record" and figure_id:
        row = conn.execute("SELECT name FROM figures WHERE id = ?", (figure_id,)).fetchone()
        figure_name = row["name"] if row else figure_id

    outlets = {a["source"] for a in articles}
    title, category, summary_text, citations, model = summarize_grounded(
        articles, figure_name, _existing_categories(conn),
        framing=framing, note=note, previous=(ev["title"], ev["summary_text"]),
        examples=examples,
    )
    return {
        "event_id": event_id,
        "title": title,
        "category": category,
        "summary_text": summary_text,
        "citations": citations,
        "outlets": sorted(outlets),
        "corroboration": len(outlets),
        "single_source": len(outlets) < 2,
        "model": model,
    }


def store_draft(conn: sqlite3.Connection, draft: dict) -> None:
    """Make a draft the event's entry, and mark the event summarized. Does not commit."""
    event_id = draft["event_id"]
    conn.execute(
        """INSERT INTO event_summaries
           (event_id, summary_text, citations_json, corroboration_count,
            single_source_flag, model, generated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(event_id) DO UPDATE SET
             summary_text=excluded.summary_text,
             citations_json=excluded.citations_json,
             corroboration_count=excluded.corroboration_count,
             single_source_flag=excluded.single_source_flag,
             model=excluded.model,
             generated_at=excluded.generated_at""",
        (event_id, draft["summary_text"], json.dumps(draft["citations"], ensure_ascii=False),
         draft["corroboration"], 1 if draft["single_source"] else 0, draft["model"],
         datetime.now(timezone.utc).isoformat()),
    )
    # The working title is the first source's headline (teaser phrasing,
    # all-caps, emoji when the source is a video channel) and event_type is a
    # keyword guess made before any of the articles' content was read closely.
    # Replacing both here — grounded in the actual documents, in the model's
    # open vocabulary rather than a fixed list — is what makes a record read as
    # the figure's own entry and lets the type taxonomy grow with the archive.
    # Either can come back empty, in which case the earlier value is kept,
    # and a title the curator set (title_by) is kept over the draft's.
    sets, params = ["status = 'approved'"], []
    if draft["title"]:
        sets.append("title = CASE WHEN title_by IS NULL THEN ? ELSE title END")
        params.append(draft["title"])
    if draft["category"]:
        sets.append("event_type = ?")
        params.append(draft["category"])
    params.append(event_id)
    conn.execute(f"UPDATE events SET {', '.join(sets)} WHERE id = ?", params)


# A draft that says the figure did nothing: the heading the prompt asks for
# and its rewordings, or (the model may leave the heading out) the bullet.
_SAID = r"(?:ucap|berucap|mengucap|pernyataan|menyatakan|kutipan|bicara|berbicara)\w*"
_DONE = r"(?:perbuatan|tindakan|bertindak|melakukan|berbuat)"
_NOTHING_TITLE_RE = re.compile(
    rf"^(?:tidak|belum)\s+(?:tercatat|ditemukan|terdapat|ada|disebut)\b"
    rf"(?:.*\b(?:{_SAID}|{_DONE})\b|\s+dalam\s+(?:dokumen|sumber))", re.I)
_NOTHING_BODY_RE = re.compile(
    r"\b(?:tidak|tanpa)\s+(?:ada|memuat|berisi|melaporkan|mencatat|tercatat|ditemukan|terdapat)\b"
    rf"[^.;]{{0,40}}(?:\b{_SAID}\b[^.;]{{0,40}}\b{_DONE}\b|\b{_DONE}\b[^.;]{{0,40}}\b{_SAID}\b)", re.I)

EMPTY_NOTE = "Otomatis: catatan kosong"


def says_nothing(title: str | None, summary: str | None) -> bool:
    """Whether a record's draft only says its figure said and did nothing in
    the articles. Such a draft is one bullet; "Menyatakan tidak ada ..." is
    the figure speaking, and an entry with more to tell stands."""
    bullets = [b for b in (summary or "").splitlines() if b.strip()]
    if len(bullets) != 1:
        return False
    return bool(_NOTHING_TITLE_RE.search((title or "").strip()) or _NOTHING_BODY_RE.search(bullets[0]))


def _settle_empty(conn: sqlite3.Connection, event_id: int, draft: dict) -> bool:
    """Take a record whose draft says nothing off the site, as a curator's
    "Bukan tindakan tokoh" does, and bring it back once a later article gives
    it something to say. A curator's own verdict is left alone. Does not
    commit. Returns whether the record is empty and down."""
    ev = conn.execute("SELECT kind, framing, curated FROM events WHERE id = ?", (event_id,)).fetchone()
    label = conn.execute("SELECT note FROM curation_labels WHERE event_id = ?", (event_id,)).fetchone()
    ours = label is not None and (label["note"] or "").startswith(EMPTY_NOTE)
    empty = (ev["kind"] == "record" and ev["framing"] != "about"
             and says_nothing(draft["title"], draft["summary_text"]))
    if not empty:
        if ours and ev["curated"] == "rejected":
            conn.execute("UPDATE events SET curated = NULL WHERE id = ?", (event_id,))
            conn.execute("DELETE FROM curation_labels WHERE event_id = ?", (event_id,))
        return False
    if ev["curated"] is not None or label is not None:
        return ours
    conn.execute("UPDATE events SET curated = 'rejected' WHERE id = ?", (event_id,))
    conn.execute(
        """INSERT INTO curation_labels
                  (event_id, verdict, reasons, note, kind, figure_id, title, summary,
                   outlets, suggested, decided_at)
           SELECT id, 'rejected', '["not_their_action"]', ?, kind, figure_id, title, ?, ?, NULL, ?
             FROM events WHERE id = ?""",
        (f"{EMPTY_NOTE}, tokoh tidak berucap atau bertindak", draft["summary_text"],
         draft["corroboration"], datetime.now(timezone.utc).isoformat(), event_id))
    return True


def summarize_event(conn: sqlite3.Connection, event_id: int) -> dict:
    """Generate a grounded entry for one event and store it.

    Sets the event status to 'approved' (the summary has been written). A
    record whose entry says its figure did nothing is kept off the site.
    Returns a small result dict for logging.
    """
    ev = conn.execute("SELECT status FROM events WHERE id = ?", (event_id,)).fetchone()
    if ev and ev["status"] == "candidate":
        # A peristiwa candidate has not cleared PERISTIWA_MIN_OUTLETS yet — see
        # cluster.promote_peristiwa. This function always ends with
        # status='approved', so calling it here would publish an
        # uncorroborated event. Enforced here, not just in call sites: a
        # broadened SQL filter in a batch script is exactly how this once
        # slipped through.
        raise ValueError(
            f"event {event_id} is still a candidate (not yet corroborated) — "
            "refusing to summarize/approve it"
        )
    draft = draft_event(conn, event_id)
    store_draft(conn, draft)
    empty = _settle_empty(conn, event_id, draft)
    conn.commit()
    return {
        "event_id": event_id,
        "outlets": draft["outlets"],
        "corroboration": draft["corroboration"],
        "single_source": draft["single_source"],
        "citations": len(draft["citations"]),
        "chars": len(draft["summary_text"]),
        "title": draft["title"],
        "category": draft["category"],
        "model": draft["model"],
        "empty": empty,
    }


def summarize_pending(conn: sqlite3.Connection,
                      limit: int | None = None) -> list[dict]:
    """Summarize every event still in 'new' status, oldest first.

    Drains the queue by default rather than taking a fixed slice. A slice left a
    permanent backlog: a crawl promotes more events than one batch covers, so
    the oldest ones kept getting summarized while the newest never did, and the
    shortfall carried over to the next run.

    The queue is small even after a bulk crawl, because an event only reaches
    'new' once it has cleared the gates — attribution for a record, distinct
    outlet corroboration for a peristiwa. A 358-article ingest produced 31
    summarizable events; the several hundred uncorroborated candidates stay out
    of it. `limit` is still there for tests and for interrupting a long first
    run.
    """
    sql = "SELECT id FROM events WHERE status = 'new' ORDER BY created_at"
    params: tuple = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    gave_up = failures.given_up(conn, "summarize")
    ids = [r["id"] for r in conn.execute(sql, params).fetchall()]
    if skipped := sum(1 for eid in ids if eid in gave_up):
        print(f"summarize: leaving out {skipped} event(s) the model timed out on "
              f"{failures.MAX_FAILURES} times (stage_failures)")
    results = []
    for eid in ids:
        if eid in gave_up:
            continue
        try:
            results.append(summarize_event(conn, eid))
        except ValueError as e:
            # A handful of events on old syncs carry no linked articles (a
            # scar from a since-fixed sync bug that once minted mismatched
            # Postgres ids). One bad row shouldn't block every event behind
            # it in the queue.
            print(f"skip event {eid}: {e}")
        except TimeoutError:
            # One answer slower than the client's timeout ended the whole
            # stage with 268 events still queued; the next run retries it,
            # up to failures.MAX_FAILURES times.
            n = failures.record(conn, "summarize", eid, "the model timed out")
            print(f"skip event {eid}: the model timed out ({n}/{failures.MAX_FAILURES})")
    return results
