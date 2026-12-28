"""Render strava_py (``stravavis``) plots for one year from the local store."""

from __future__ import annotations

import datetime as dt
import sqlite3
from collections.abc import Callable, Iterable
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

import year_store  # noqa: E402
from year_privacy import Privacy  # noqa: E402

TRACK_PLOTS = ("facets", "map", "elevations", "landscape")
PLOTS = TRACK_PLOTS + ("calendar", "dumbbell")
POINT_COLUMNS = ["lon", "lat", "ele", "time", "name", "dist"]
# stravavis parses "Activity Date" with this layout (English month names).
STRAVAVIS_DATE_FORMAT = "%b %d, %Y, %I:%M:%S %p"


def points_frame(conn: sqlite3.Connection, activities: Iterable[sqlite3.Row],
                 privacy: Privacy) -> pd.DataFrame:
    """Visible GPS points in the layout stravavis expects (``time`` is naive UTC).

    ``name`` is the activity ID. A row of NaN separates an activity's visible
    runs, so line plots never bridge an area that ``privacy`` hides.
    """
    frames = []
    for activity in activities:
        rows = conn.execute(
            "SELECT lat, lon, ele, dist, t FROM samples WHERE activity_id = ? "
            "AND lat IS NOT NULL AND lon IS NOT NULL ORDER BY t",
            (activity["id"],),
        ).fetchall()
        start = year_store.samples_start_utc(activity).replace(tzinfo=None)
        lat, lon, ele, dist, time = [], [], [], [], []
        for index, run in enumerate(privacy.segments([tuple(row) for row in rows])):
            if index:
                for column in (lat, lon, ele, dist, time):
                    column.append(None)
            for point_lat, point_lon, point_ele, point_dist, t in run:
                lat.append(point_lat)
                lon.append(point_lon)
                ele.append(point_ele)
                dist.append(point_dist)
                time.append(start + dt.timedelta(seconds=t))
        if lat:
            frames.append(pd.DataFrame({
                "lon": pd.Series(lon, dtype=float),
                "lat": pd.Series(lat, dtype=float),
                "ele": pd.Series(ele, dtype=float),
                "time": pd.Series(pd.to_datetime(time)),
                "name": str(activity["id"]),
                "dist": pd.Series(dist, dtype=float),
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


def _draw(plot: Callable, *args, **kwargs) -> None:
    """Call a stravavis plot and close the figures it leaves open."""
    before = set(plt.get_fignums())
    try:
        plot(*args, **kwargs)
    finally:
        for number in set(plt.get_fignums()) - before:
            plt.close(number)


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
    if not activities:
        raise ValueError(f"No activities in {year}")
    outdoor = [a for a in activities if not year_store.is_virtual(a)]
    written: list[Path] = []

    def target(plot: str) -> str:
        path = out_dir / f"{year}-{plot}.png"
        written.append(path)
        return str(path)

    if any(p in TRACK_PLOTS for p in plots):
        if privacy.unresolved:
            raise ValueError("No home area to hide: pass --home LAT,LON, or --privacy-radius 0 "
                             "to draw tracks unmasked")
        frame = points_frame(conn, outdoor, privacy)
        if frame.empty:
            raise ValueError(f"No GPS tracks for {year}")
        if "facets" in plots:
            from stravavis.plot_facets import plot_facets
            _draw(plot_facets, frame, output_file=target("facets"))
        if "map" in plots:
            from stravavis.plot_map import plot_map
            _draw(plot_map, frame, None, None, None, None, 0.4, 0.4, target("map"))
        if "elevations" in plots:
            from stravavis.plot_elevations import plot_elevations
            _draw(plot_elevations, frame, output_file=target("elevations"))
        if "landscape" in plots:
            from stravavis.plot_landscape import plot_landscape
            _draw(plot_landscape, frame, output_file=target("landscape"))

    if "calendar" in plots:
        from stravavis.plot_calendar import plot_calendar
        _draw(plot_calendar, activities_frame(activities, tz), year, year, None, 15, 9,
              target("calendar"))
    if "dumbbell" in plots:
        from stravavis.plot_dumbbell import plot_dumbbell
        _draw(plot_dumbbell, activities_frame(activities, None), year, year, str(tz), 34, 34,
              target("dumbbell"))
    return written
