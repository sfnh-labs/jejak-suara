"""Command-line orchestration for the pipeline.

    python -m jejak.cli init                 # create the database
    python -m jejak.cli ingest               # pull RSS -> articles
    python -m jejak.cli backfill             # walk outlet archives backwards
    python -m jejak.cli fetch                # backfill full article bodies
    python -m jejak.cli mentions             # discover figures from coverage; other figures'
                                             # statements become articles of theirs (actors.py)
    python -m jejak.cli cluster              # articles -> events
    python -m jejak.cli link                 # propose record -> peristiwa links
    python -m jejak.cli participants         # whom each quote is about, then everyone each record concerns
    python -m jejak.cli summarize            # grounded drafts for new events
    python -m jejak.cli sentiment            # public-reaction scores for approved events
    python -m jejak.cli figure-stance        # stance toward the figure, from comments naming them
    python -m jejak.cli buzzer               # coordinated-engagement detection
    python -m jejak.cli suggest [--auto-hide] # guess curator verdicts from /kurasi labels
    python -m jejak.cli curation-report      # what the /kurasi labels say, for rule-writing
    python -m jejak.cli organizations        # link every office to its organisation (organizations.toml)
    python -m jejak.cli offices [--no-model] # propose a main office (role – organisation) for the
                                             # figures whose first office names no linked one
    python -m jejak.cli points               # open questions per catatan for /kurasi to ask,
                                             # and auto-answers for the kinds switched on there
    python -m jejak.cli doubtful-speakers    # checks for quotes given a speaker on a bare first
                                             # or last name the matcher now turns down
    python -m jejak.cli timeline <figure_id> # approved, publishable events

Taking an event off the public site is not done here — that is `/kurasi` in the
deployed web app, which writes `events.curated` straight to Postgres.
    python -m jejak.cli youtube-ingest       # search YouTube + fetch transcripts
    python -m jejak.cli translate            # auto-translate non-ID articles
    python -m jejak.cli refile [--dry-run]   # hand decided names their clustered history
    python -m jejak.cli run                  # ingest + backfill + fetch + translate + mentions + cluster + link + summarize [+ sentiment + buzzer]
"""
from __future__ import annotations

import argparse
import os
import socket
import sys

import re

from datetime import date

from . import backfill as backfill_mod
from . import cluster as cluster_mod
from . import buzzer as buzzer_mod
from . import actors, db, fetch, figure_stance, ingest, link, mentions, participants, quotes, sentiment, subjects, summarize, timeline as timeline_mod
from . import refile, translate
from . import curation_points, curation_suggest
from . import youtube_ingest

_BULAN = [
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]


def _fmt_date(raw: str | None) -> str:
    if not raw:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw)
    if not m:
        return raw
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    label = f"{d} {_BULAN[mo]} {y}"
    if "T" in raw:
        t = raw.split("T")[1].split("+")[0].split("Z")[0]
        if t.endswith(":00"):
            t = t[:-3]
        label += f" {t[:5]}"
    return label


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
    # A floor for any socket opened without its own timeout. Every urlopen
    # here passes one, yet a sentiment stage still sat in a blocking TLS read
    # for three days; this makes such a read fail after a few minutes instead.
    socket.setdefaulttimeout(300)

    parser = argparse.ArgumentParser(prog="jejak")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("ingest")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("--limit", type=int, default=50,
                         help="how many article bodies to fetch (default 50). "
                              "Raise it when backfill is adding history faster "
                              "than the default drains the queue.")
    p_ment = sub.add_parser("mentions")
    p_ment.add_argument("--limit", type=int, default=500,
                        help="how many unscanned articles to mine (default 500)")
    p_ment.add_argument("--reattribute", action="store_true",
                        help="also re-run attribution over EVERY article, not "
                             "just the unclustered ones. Rebuilds affected "
                             "events and deletes the summaries of any that end "
                             "up empty — a repair tool, not part of a run.")
    p_ment.add_argument("--gains-only", action="store_true",
                        help="with --reattribute: hand history to newly "
                             "discovered figures, but leave an article whose "
                             "owner the current rule no longer claims where it "
                             "is. Adds records without taking published ones "
                             "apart.")
    p_refile = sub.add_parser("refile", help="hand names decided in /kurasi/kandidat "
                              "the articles already clustered that are theirs")
    p_refile.add_argument("--dry-run", action="store_true", help="count, write nothing")
    sub.add_parser("cluster")
    sub.add_parser("link")
    sub.add_parser("summarize")
    p_quotes = sub.add_parser("quotes")
    p_quotes.add_argument("--full", action="store_true",
                          help="reread every article, not just the ones not read yet")
    sub.add_parser("participants")
    sub.add_parser("sentiment")
    p_fs = sub.add_parser("figure-stance")
    p_fs.add_argument("--limit", type=int, default=None)
    p_fs.add_argument("--audit", action="store_true",
                      help="print which words matched each figure, then stop")
    sub.add_parser("buzzer")
    p_sg = sub.add_parser("suggest")
    p_sg.add_argument("--auto-hide", action="store_true",
                      help="let proven suggestions take events off the site "
                           "(same as JEJAK_AUTO_HIDE=1)")
    sub.add_parser("curation-report")
    sub.add_parser("points")
    sub.add_parser("doubtful-speakers")
    p_rc = sub.add_parser("recluster-peristiwa",
                          help="cluster recent peristiwa again under the current rules")
    p_rc.add_argument("since", help="peristiwa dated this day or later (YYYY-MM-DD)")
    p_rc.add_argument("--apply", action="store_true", help="write it; without, only count")
    p_mp = sub.add_parser("merge-peristiwa", help="merge peristiwa that are one story into one event")
    p_mp.add_argument("keep", type=int, help="the event that stays")
    p_mp.add_argument("dups", type=int, nargs="+", help="the events merged into it")
    p_mp.add_argument("--stray", action="append", default=[], metavar="ARTICLE",
                      help="an article of theirs that is about something else: set aside (repeatable)")
    p_mp.add_argument("--apply", action="store_true", help="write it; without, only count")
    p_ce = sub.add_parser("cluster-eval",
                          help="score the peristiwa clustering against the curator's article labels")
    p_ce.add_argument("since", help="replay peristiwa dated this day or later (YYYY-MM-DD)")
    p_ce.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                      help="try a jejak.cluster constant at another value (repeatable)")
    p_rv = sub.add_parser("review-points", help="Sonnet answers open curation points, applied where switched on and proven")
    p_rv.add_argument("--budget", type=int, default=None,
                      help="most points to ask this run (default JEJAK_REVIEW_BUDGET, 1000)")
    p_rv.add_argument("--skip", action="append", default=[], metavar="KIND",
                      choices=("pembicara", "tentang", "terkait", "peristiwa", "lini"),
                      help="a kind of point not to ask about this run (repeatable)")
    # Curation upkeep: draft what /kurasi left undone, learn from the curator.
    sub.add_parser("kurasi")
    sub.add_parser("organizations")
    p_of = sub.add_parser("offices")
    p_of.add_argument("--no-model", action="store_true",
                      help="only the proposals read off a figure's own label")
    p_of.add_argument("--limit", type=int, default=None, help="model calls this run")
    sub.add_parser("translate")
    sub.add_parser("run")
    p_bf = sub.add_parser("backfill")
    p_bf.add_argument("--days", type=int, default=1,
                      help="how many further days of archive to walk (default 1)")
    p_bf.add_argument("--until", type=date.fromisoformat,
                      default=backfill_mod.DEFAULT_FLOOR,
                      help="oldest date to walk back to, YYYY-MM-DD")
    p_bf.add_argument("--general", action="store_true",
                      help="also keep articles that name no tracked figure "
                           "(peristiwa material; far more rows)")
    sub.add_parser("youtube-ingest")
    p_tl = sub.add_parser("timeline"); p_tl.add_argument("figure_id")

    args = parser.parse_args(argv)

    if args.cmd == "init":
        db.init_db()
        print(f"initialised {db.DEFAULT_DB}")
        return 0

    conn = db.connect()
    conn.executescript(db.SCHEMA)
    db.migrate(conn)
    try:
        if args.cmd in ("ingest", "run"):
            print("ingest:", ingest.ingest(conn))
        if args.cmd in ("backfill", "run"):
            print("backfill:", backfill_mod.backfill(
                conn,
                days=getattr(args, "days", 1),
                floor=getattr(args, "until", backfill_mod.DEFAULT_FLOOR),
                general=getattr(args, "general", False),
            ))
        if args.cmd == "youtube-ingest":
            print("youtube-ingest:", youtube_ingest.ingest_youtube(conn))
            print("ingest:", ingest.ingest(conn))
        if args.cmd in ("fetch", "run"):
            print("fetch:", fetch.fetch_bodies(conn, limit=getattr(args, "limit", 50)))
        if args.cmd in ("translate", "run"):
            print("translate:", translate.translate_articles(conn))
        if args.cmd == "run" and os.environ.get("YOUTUBE_API_KEY"):
            print("youtube-ingest:", youtube_ingest.ingest_youtube(conn))
        if args.cmd in ("mentions", "run"):
            # Discovery of new names from the coverage itself; they wait in
            # the curator's queue. Runs before clustering so the roster as it
            # stands now — including figures a curator accepted since the last
            # run, and aliases folded in just now — can own articles about to
            # be clustered: attribution happened at ingest time, under the
            # older roster, so the unclustered ones are re-checked. That pass
            # is additive (no clustered article moves), so it always runs.
            stats = mentions.record_mentions(
                conn, limit=getattr(args, "limit", 500))
            print("mentions:", stats)
            print("reattribute:", ingest.reattribute(
                conn,
                only_unclustered=not getattr(args, "reattribute", False),
                gains_only=getattr(args, "gains_only", False),
            ))
            # Names decided in /kurasi/kandidat take their history too, not
            # only the articles still to be clustered (jejak/refile.py).
            print("refile:", refile.refile(conn))
            # After reattribution: a statement by a figure promoted just now
            # is copied out too, before clustering makes records of it.
            print("actors:", actors.derive(conn, limit=getattr(args, "limit", 500)))
        if args.cmd == "refile":
            print("refile:", refile.refile(conn, dry_run=args.dry_run))
        if args.cmd in ("cluster", "run"):
            print("cluster:", cluster_mod.cluster(conn))
        if args.cmd in ("link", "run"):
            print("link:", link.link_records(conn))
            print("follow-ups:", link.link_followups(conn))
        if args.cmd in ("quotes", "run"):
            print("quotes:", quotes.quote_pending(conn, full=getattr(args, "full", False)))
        if args.cmd in ("participants", "run"):
            # Whom each quote is about first: they are Terkait too.
            print("subjects:", subjects.backfill(conn))
            print("participants:", participants.backfill(conn))
        if args.cmd in ("summarize", "run"):
            try:
                for res in summarize.summarize_pending(conn):
                    print("summarized:", res)
            except RuntimeError as e:
                print(f"skip summarize: {e}")
        if args.cmd in ("sentiment", "run"):
            results = sentiment.sentiment_pending(conn)
            if not results:
                print("no approved events need sentiment.")
            for res in results:
                note = res.get("note")
                score = res.get("score")
                score_str = f"{score:+.2f}" if score is not None else "?"
                n = res.get("sample_size", 0)
                flag = f"  ⚠ {note}" if note else ""
                q = f"  q={res['query']!r}" if res.get("query") and res.get("channel") == "youtube" else ""
                print(f"sentiment [{res.get('channel','?')}]: "
                      f"{res.get('label','?')} "
                      f"(score={score_str}, "
                      f"n={n}){flag}{q}")
        if args.cmd == "figure-stance":
            if args.audit:
                figure_stance.audit(conn)
            else:
                for res in figure_stance.label_pending(conn, args.limit):
                    print("figure-stance:", res)
        if args.cmd in ("buzzer", "run"):
            print("buzzer:", buzzer_mod.analyze_all(conn))
        if args.cmd == "suggest":
            res = curation_suggest.run(conn, auto_hide=True if args.auto_hide else None)
            print("suggest:", res)
        if args.cmd == "points":
            print("points:", curation_points.run(conn))
        if args.cmd == "doubtful-speakers":
            print("doubtful-speakers:", curation_points.open_doubtful_speakers(conn))
        if args.cmd == "recluster-peristiwa":
            print("recluster-peristiwa:", cluster_mod.recluster_peristiwa(conn, args.since, apply=args.apply))
        if args.cmd == "merge-peristiwa":
            from . import merge_events
            try:
                stats = merge_events.merge_peristiwa(conn, args.keep, args.dups, args.stray)
            except merge_events.Refused as e:
                raise SystemExit(f"merge-peristiwa: {e}")
            if args.apply:
                conn.commit()
                cluster_mod.promote_peristiwa(conn)
            else:
                conn.rollback()
            print("merge-peristiwa:" if args.apply else "merge-peristiwa (nothing written):", stats)
        if args.cmd == "cluster-eval":
            from . import cluster_labels
            sets = dict(x.split("=", 1) for x in args.set)
            unknown = [k for k in sets if not hasattr(cluster_mod, k)]
            if unknown:
                raise SystemExit(f"no such constant in jejak.cluster: {', '.join(unknown)}")
            print("cluster-eval:", cluster_labels.evaluate(conn, args.since, {k: float(v) for k, v in sets.items()}))
        if args.cmd == "review-points":
            from . import point_review
            print("review-points:", point_review.review_points(conn, args.budget, args.skip))
            # Speakers it named: tracked after all, made hidden figures, or
            # (a single name, a name turned down) left for /kandidat.
            print("speakers:", {"resolved": point_review.resolve_names(conn),
                                **point_review.create_speakers(conn),
                                **point_review.feed_candidates(conn)})
            from . import candidate_queue
            print("names queue:", candidate_queue.refresh(conn))
            conn.commit()
            # After reviewing, so this run's answers are applied in this run.
            print("sonnet-auto:", point_review.apply_sonnet(conn))
            # After applying, so quotes moved this run count toward the bar.
            print("speakers listed:", point_review.list_speakers(conn))
        if args.cmd == "kurasi":
            from . import kurasi
            print("kurasi:", kurasi.run_stage(conn))
        if args.cmd in ("kurasi", "organizations"):
            # After curation upkeep, so offices edited or accepted since the
            # last run are linked before anything reads them.
            from . import organizations
            print("organizations:", organizations.run(conn))
            if args.cmd == "organizations":
                for org, n in organizations.unlinked(conn)[:40]:
                    print(f"  unlinked: {org} ({n})")
        if args.cmd == "offices":
            from . import offices
            print("offices:", offices.propose(conn, use_model=not args.no_model,
                                              limit=args.limit or offices.MODEL_LIMIT))
        if args.cmd == "curation-report":
            print(curation_suggest.report(conn))
        if args.cmd == "timeline":
            for ev in timeline_mod.for_figure(conn, args.figure_id):
                print(f"\n● {_fmt_date(ev['date'])}  (corroborated by {ev['corroboration']} outlet/s)")
                print(f"  {ev['summary']}")
                if ev["sentiment"]:
                    s = ev["sentiment"]
                    print(f"  ↳ {s['channel']}: {s['label']} "
                          f"(score {s['score']:+.2f}, n={s['sample_size']})")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
