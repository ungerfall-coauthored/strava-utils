#!/usr/bin/env python3
"""Year-in-review tools for your own Strava bulk export.

Examples (run from ``infographic-group``):
    python year.py import ~/Downloads/export_12345678.zip
    python year.py home
    python year.py cards --year 2026
    python year.py classic --year 2026
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import sqlite3
import sys
from pathlib import Path

import year_store
from year_privacy import DEFAULT_RADIUS_M, OFFSET_SHARE, detect_places, resolve_privacy

DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "output"


def _positive(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"expected a positive number, got {text!r}")
    return value


def _add_render_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--year", type=int, default=dt.date.today().year,
                        help="Calendar year in local time (default: this year)")
    parser.add_argument("--out", help="Output directory (default: <repo>/output/year-<YEAR>)")
    parser.add_argument("--timezone",
                        help="IANA time zone for local times (default: $STRAVA_UTILS_TZ or system)")
    parser.add_argument("--home", metavar="LAT,LON", action="append",
                        help="Place to hide instead of the detected ones; repeat for several")
    parser.add_argument("--privacy-radius", type=float, default=DEFAULT_RADIUS_M, metavar="M",
                        help="Never draw tracks this close to a hidden place "
                             f"(default: {DEFAULT_RADIUS_M:.0f}; 0 draws tracks unmasked)")


def _privacy(conn, args):
    return resolve_privacy(conn, args.home, args.privacy_radius)


def _cmd_import(conn, args) -> int:
    import year_import

    def progress(done: int, total: int) -> None:
        print(f"\r  parsed {done}/{total} activity files", end="", flush=True)

    report = year_import.import_export(args.export, conn, min_interval=args.min_interval,
                                       workers=args.workers, progress=progress)
    print()
    print(f"Imported {report.activities} activities "
          f"({report.with_samples} with samples, {report.without_file} without a file).")
    if report.removed:
        print(f"  Removed {report.removed} activities that are no longer in the export.")
    if report.missing_files:
        print(f"  {len(report.missing_files)} listed files were missing from the export.")
    for activity_id, error in sorted(report.errors.items()):
        print(f"  activity {activity_id}: {error}", file=sys.stderr)
    return 0


def _cmd_home(conn, args) -> int:
    places = detect_places(conn)
    if not places:
        print("No place detected where 3 or more activities start or end.")
        return 1
    print("Places where 3 or more of your activities start or end (number of starts and ends):")
    for place in places:
        print(f"  {place.lat:.4f},{place.lon:.4f}  ({place.endpoints})")
    print(f"Tracks never come within --privacy-radius ({DEFAULT_RADIUS_M:.0f} m by default) of "
          f"these places. Each hidden area is {1 + OFFSET_SHARE:g} times that radius and is "
          "shifted at random so that it is not centered on its place. Choose the places "
          "yourself with --home LAT,LON (repeatable).")
    return 0


def _cmd_classic(conn, args) -> int:
    import year_classic

    tz = year_store.resolve_timezone(args.timezone)
    out = Path(args.out).expanduser() if args.out else DEFAULT_OUTPUT / f"year-{args.year}"
    plots = year_classic.PLOTS if "all" in args.plots else args.plots
    types = {t.strip() for t in args.types.split(",") if t.strip()} if args.types else None
    for path in year_classic.render_classic(conn, args.year, out, tz, _privacy(conn, args),
                                            plots, types):
        print(f"Saved {path}")
    return 0


def _cmd_cards(conn, args) -> int:
    import year_render

    tz = year_store.resolve_timezone(args.timezone)
    out = Path(args.out).expanduser() if args.out else DEFAULT_OUTPUT / f"year-{args.year}"
    names = year_render.CARDS if "all" in args.only else args.only
    options = year_render.CardOptions(ftp=args.ftp, max_hr=args.max_hr, rest_hr=args.rest_hr,
                                      chain_km=args.chain_km, tire_km=args.tire_km)
    written, skipped = year_render.render_cards(conn, args.year, tz, _privacy(conn, args), out,
                                                names, options)
    for path in written:
        print(f"Saved {path}")
    if not written:
        print(f"error: not enough data in {args.year} for: {', '.join(skipped)}", file=sys.stderr)
        return 1
    if skipped:
        print(f"Not enough data for: {', '.join(skipped)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", help=f"SQLite database (default: {year_store.default_db_path()})")
    commands = parser.add_subparsers(dest="command", required=True)

    import_parser = commands.add_parser("import", help="Load a Strava bulk export (.zip or folder)")
    import_parser.add_argument("export", help="Path to the export .zip or extracted folder")
    import_parser.add_argument("--min-interval", type=float, default=1.0, metavar="S",
                               help="Keep at most one sample per S seconds (default: 1)")
    import_parser.add_argument("--workers", type=int,
                               help="Parallel file parsers (default: CPU count, max 8)")

    commands.add_parser("home", help="List the detected places that privacy masking hides")

    classic_parser = commands.add_parser("classic", help="Render strava_py plots for one year")
    _add_render_args(classic_parser)
    classic_parser.add_argument("--types", help="Comma-separated activity types (default: all)")
    classic_parser.add_argument("--plots", nargs="+", default=["all"],
                                choices=["all", "facets", "map", "elevations", "landscape",
                                         "calendar", "dumbbell"])

    cards_parser = commands.add_parser("cards", help="Render the 1080×1920 year-in-review cards")
    _add_render_args(cards_parser)
    cards_parser.add_argument("--only", nargs="+", default=["all"],
                              choices=["all", "new-roads", "climbs", "rhythm", "daylight", "form",
                                       "compass", "garage"], help="Cards to render (default: all)")
    cards_parser.add_argument("--ftp", type=_positive, metavar="W",
                              help="Functional threshold power (default: 95%% of best 20 min)")
    cards_parser.add_argument("--max-hr", type=_positive, metavar="BPM",
                              help="Maximum heart rate (default: from your data)")
    cards_parser.add_argument("--rest-hr", type=_positive, metavar="BPM",
                              help="Resting heart rate (default: 60)")
    cards_parser.add_argument("--chain-km", type=_positive, default=3000.0, metavar="KM",
                              help="Kilometers per chain for the wear estimate (default: 3000)")
    cards_parser.add_argument("--tire-km", type=_positive, default=5000.0, metavar="KM",
                              help="Kilometers per set of tires (default: 5000)")

    args = parser.parse_args(argv)
    handler = {"import": _cmd_import, "home": _cmd_home, "classic": _cmd_classic,
               "cards": _cmd_cards}[args.command]
    try:
        conn = year_store.connect(args.db)
        try:
            return handler(conn, args)
        finally:
            conn.close()
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
