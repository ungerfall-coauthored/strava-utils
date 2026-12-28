#!/usr/bin/env python3
"""Year-in-review tools for your own Strava bulk export.

Examples (run from ``infographic-group``):
    python year.py import ~/development/ungerfall-coauthored/strava-export/export.zip
    python year.py home
    python year.py classic --year 2026
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

import year_store
from year_privacy import DEFAULT_RADIUS_M, detect_home, resolve_privacy

DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "output"


def _add_render_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--year", type=int, default=dt.date.today().year,
                        help="Calendar year in local time (default: this year)")
    parser.add_argument("--out", help="Output directory (default: <repo>/output/year-<YEAR>)")
    parser.add_argument("--timezone",
                        help="IANA time zone for local times (default: $STRAVA_UTILS_TZ or system)")
    parser.add_argument("--home", metavar="LAT,LON",
                        help="Center of the hidden home area (default: detected)")
    parser.add_argument("--privacy-radius", type=float, default=DEFAULT_RADIUS_M, metavar="M",
                        help=f"Hide track points this close to home (default: {DEFAULT_RADIUS_M:.0f}; 0 disables)")
    parser.add_argument("--types", help="Comma-separated activity types to include (default: all)")


def _privacy(conn, args):
    privacy = resolve_privacy(conn, args.home, args.privacy_radius)
    if args.privacy_radius > 0 and not privacy.active:
        print("warning: no home area detected; tracks are not masked. Pass --home LAT,LON.",
              file=sys.stderr)
    return privacy


def _cmd_import(conn, args) -> int:
    import year_import

    def progress(done: int, total: int) -> None:
        print(f"\r  parsed {done}/{total} activity files", end="", flush=True)

    report = year_import.import_export(args.export, conn, min_interval=args.min_interval,
                                       workers=args.workers, progress=progress)
    print()
    print(f"Imported {report.activities} activities "
          f"({report.with_samples} with samples, {report.without_file} without a file).")
    if report.missing_files:
        print(f"  {len(report.missing_files)} listed files were missing from the export.")
    for activity_id, error in sorted(report.errors.items()):
        print(f"  activity {activity_id}: {error}", file=sys.stderr)
    return 0


def _cmd_home(conn, args) -> int:
    home = detect_home(conn)
    if home is None:
        print("No home area detected (fewer than 3 activities start or end in one place).")
        return 1
    print(f"Detected home area: {home.lat:.4f},{home.lon:.4f} "
          f"({home.endpoints} activity starts/ends within ~250 m).")
    print("Points within --privacy-radius of it are hidden; override with --home LAT,LON.")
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

    commands.add_parser("home", help="Show the detected home area that privacy masking hides")

    classic_parser = commands.add_parser("classic", help="Render strava_py plots for one year")
    _add_render_args(classic_parser)
    classic_parser.add_argument("--plots", nargs="+", default=["all"],
                                choices=["all", "facets", "map", "elevations", "landscape",
                                         "calendar", "dumbbell"])

    args = parser.parse_args(argv)
    conn = year_store.connect(args.db)
    try:
        handler = {"import": _cmd_import, "home": _cmd_home, "classic": _cmd_classic}
        return handler[args.command](conn, args)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
