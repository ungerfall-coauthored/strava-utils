"""Render strava_py (``stravavis``) plots for one year from the local store."""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Iterable
from pathlib import Path

import pandas as pd

import year_store
from year_privacy import Privacy

PLOTS = ("facets", "map", "elevations", "landscape", "calendar", "dumbbell")
POINT_COLUMNS = ["lon", "lat", "ele", "time", "name", "dist"]
# stravavis parses "Activity Date" with this layout (English month names).
STRAVAVIS_DATE_FORMAT = "%b %d, %Y, %I:%M:%S %p"


def points_frame(conn: sqlite3.Connection, activities: Iterable[sqlite3.Row],
                 privacy: Privacy, split_hidden: bool) -> pd.DataFrame:
    """Visible GPS points in the layout stravavis expects (``time`` is naive UTC).

    With ``split_hidden`` each visible run gets its own name, so line plots do
    not bridge the hidden area around home.
    """
    frames = []
    for activity in activities:
        rows = conn.execute(
            "SELECT lat, lon, ele, dist, t FROM samples WHERE activity_id = ? "
            "AND lat IS NOT NULL AND lon IS NOT NULL ORDER BY t",
            (activity["id"],),
        ).fetchall()
        start = year_store.start_utc(activity).replace(tzinfo=None)
        for index, run in enumerate(privacy.segments([tuple(row) for row in rows])):
            frames.append(pd.DataFrame({
                "lon": [point[1] for point in run],
                "lat": [point[0] for point in run],
                "ele": [point[2] for point in run],
                "time": [start + dt.timedelta(seconds=point[4]) for point in run],
                "name": f"{activity['id']}-{index}" if split_hidden else str(activity["id"]),
                "dist": [point[3] for point in run],
            }))
    if not frames:
        return pd.DataFrame(columns=POINT_COLUMNS)
    return pd.concat(frames, ignore_index=True)


def activities_frame(activities: Iterable[sqlite3.Row], tz: dt.tzinfo | None) -> pd.DataFrame:
    """``activities.csv`` columns used by stravavis; dates are local when ``tz`` is set."""
    rows = []
    for activity in activities:
        start = year_store.start_utc(activity)
        if tz is not None:
            start = start.astimezone(tz)
        rows.append({
            "Activity Date": start.strftime(STRAVAVIS_DATE_FORMAT),
            "Distance": (activity["distance_m"] or 0.0) / 1000.0,
            "Elapsed Time": activity["elapsed_s"] or 0.0,
        })
    return pd.DataFrame(rows, columns=["Activity Date", "Distance", "Elapsed Time"])


def render_classic(conn: sqlite3.Connection, year: int, out_dir: str | Path,
                   tz: dt.tzinfo, privacy: Privacy, plots: Iterable[str] = PLOTS,
                   types: set[str] | None = None) -> list[Path]:
    """Write ``<year>-<plot>.png`` files and return their paths."""
    plots = list(plots)
    unknown = sorted(set(plots) - set(PLOTS))
    if unknown:
        raise ValueError(f"Unknown plots: {', '.join(unknown)}")
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)

    activities = year_store.activities_in_year(conn, year, tz, types)
    outdoor = [a for a in activities if not year_store.is_virtual(a)]
    written: list[Path] = []

    def target(plot: str) -> str:
        path = out_dir / f"{year}-{plot}.png"
        written.append(path)
        return str(path)

    track_plots = [p for p in plots if p in ("facets", "map", "elevations", "landscape")]
    if track_plots:
        whole = points_frame(conn, outdoor, privacy, split_hidden=False)
        if whole.empty:
            raise ValueError(f"No GPS tracks for {year}")
        if "facets" in plots:
            from stravavis.plot_facets import plot_facets
            plot_facets(whole, output_file=target("facets"))
        if "map" in plots:
            from stravavis.plot_map import plot_map
            split = points_frame(conn, outdoor, privacy, split_hidden=True)
            plot_map(split, None, None, None, None, 0.4, 0.4, target("map"))
        if "elevations" in plots:
            from stravavis.plot_elevations import plot_elevations
            plot_elevations(whole, output_file=target("elevations"))
        if "landscape" in plots:
            from stravavis.plot_landscape import plot_landscape
            plot_landscape(whole, output_file=target("landscape"))

    if "calendar" in plots:
        from stravavis.plot_calendar import plot_calendar
        plot_calendar(activities_frame(activities, tz), year, year, None, 15, 9,
                      target("calendar"))
    if "dumbbell" in plots:
        from stravavis.plot_dumbbell import plot_dumbbell
        plot_dumbbell(activities_frame(activities, None), year, year, str(tz), 34, 34,
                      target("dumbbell"))
    return written
