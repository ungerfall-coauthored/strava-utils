"""New Roads Atlas: where you rode for the first time this year."""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
from dataclasses import dataclass, field

import numpy as np

import year_cards
import year_metrics
import year_store
from year_privacy import EARTH_RADIUS_M, Privacy, haversine_m

CELL_DEG = 0.001          # about 110 m north-south; longitude is scaled to match
STEP_M = 50.0             # spacing used to mark every cell a segment crosses
FRESH_WINDOW_M = 300.0    # a cell stays "new" while the ride is still passing through it
DRAW_SPACING_M = 40.0     # thin drawn polylines to keep images light
MAX_JUMP_M = 2000.0       # GPS jumps longer than this are skipped


@dataclass
class NewRoads:
    total_m: float = 0.0
    new_m: float = 0.0
    new_by_month: list[float] = field(default_factory=lambda: [0.0] * 12)
    # (lat1, lon1, lat2, lon2, month index of first ride this year, or -1 if known before)
    segments: list[tuple] = field(default_factory=list)

    @property
    def share(self) -> float:
        return self.new_m / self.total_m if self.total_m else 0.0


def _haversine_m(lat1: np.ndarray, lon1: np.ndarray, lat2: np.ndarray, lon2: np.ndarray) -> np.ndarray:
    """:func:`year_privacy.haversine_m` for arrays."""
    dlat = np.radians(lat2 - lat1)
    dlon = np.radians(lon2 - lon1)
    a = (np.sin(dlat / 2) ** 2
         + np.cos(np.radians(lat1)) * np.cos(np.radians(lat2)) * np.sin(dlon / 2) ** 2)
    return EARTH_RADIUS_M * 2 * np.arcsin(np.sqrt(np.minimum(1.0, a)))


class _Grid:
    def __init__(self, lat0: float):
        self.lon_scale = math.cos(math.radians(lat0))

    def cell(self, lat: float, lon: float) -> tuple[int, int]:
        return math.floor(lat / CELL_DEG), math.floor(lon * self.lon_scale / CELL_DEG)

    def cells_along(self, a: tuple[float, float], b: tuple[float, float], length: float) -> set:
        steps = max(1, math.ceil(length / STEP_M))
        return {
            self.cell(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
            for i in range(steps + 1)
        }

    def track_cells(self, track: list[tuple[float, float]]) -> set:
        """:meth:`cells_along` for every step of ``track`` up to ``MAX_JUMP_M``, with numpy."""
        if len(track) < 2:
            return set()
        lat, lon = np.asarray(track, dtype=float).T
        lengths = _haversine_m(lat[:-1], lon[:-1], lat[1:], lon[1:])
        kept = np.flatnonzero(lengths <= MAX_JUMP_M)
        steps = np.maximum(1, np.ceil(lengths[kept] / STEP_M)).astype(np.int64)
        counts = steps + 1
        start = np.repeat(kept, counts)
        index = np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
        divisor = np.repeat(steps, counts)
        lat_at = lat[start] + (lat[start + 1] - lat[start]) * index / divisor
        lon_at = lon[start] + (lon[start + 1] - lon[start]) * index / divisor
        rows = np.floor(lat_at / CELL_DEG).astype(np.int64)
        columns = np.floor(lon_at * self.lon_scale / CELL_DEG).astype(np.int64)
        return set(zip(rows.tolist(), columns.tolist()))


def _outdoor_rides(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return [a for a in conn.execute("SELECT * FROM activities ORDER BY start_utc")
            if year_metrics.is_ride(a) and not year_store.is_virtual(a)]


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo) -> NewRoads | None:
    rides = _outdoor_rides(conn)
    earlier = [a for a in rides if year_store.local_start(a, tz).year < year]
    target = [a for a in rides if year_store.local_start(a, tz).year == year]
    starts = year_metrics.start_positions(conn, target)
    if not starts:
        return None
    grid = _Grid(sum(row["lat"] for row in starts) / len(starts))

    known: set = set()
    for activity in earlier:
        known |= grid.track_cells(year_store.track(conn, activity["id"]))

    result = NewRoads()
    # Cells first ridden this year: (activity id, distance along that ride, month index).
    first_seen: dict = {}
    for activity in target:
        month = year_store.local_start(activity, tz).month - 1
        along = 0.0
        previous = None
        drawn_from = None
        for point in year_store.track(conn, activity["id"]):
            if previous is not None:
                length = haversine_m(*previous, *point)
                if length > MAX_JUMP_M:
                    previous, drawn_from = point, point
                    continue
                along += length
                result.total_m += length
                for cell in grid.cells_along(previous, point, length):
                    if cell not in known:
                        known.add(cell)
                        first_seen[cell] = (activity["id"], along, month)
                # New while still inside a cell this ride entered moments ago; riding back
                # along the same road later in the ride does not count twice.
                seen = first_seen.get(grid.cell((previous[0] + point[0]) / 2,
                                                (previous[1] + point[1]) / 2))
                if seen and seen[0] == activity["id"] and along - seen[1] <= FRESH_WINDOW_M:
                    result.new_m += length
                    result.new_by_month[month] += length
                if drawn_from is None:
                    drawn_from = previous
                if haversine_m(*drawn_from, *point) >= DRAW_SPACING_M:
                    middle = grid.cell((drawn_from[0] + point[0]) / 2, (drawn_from[1] + point[1]) / 2)
                    seen = first_seen.get(middle)
                    result.segments.append((*drawn_from, *point, seen[2] if seen else -1))
                    drawn_from = point
            previous = point
    return result


def month_colors() -> np.ndarray:
    import matplotlib

    return matplotlib.colormaps["turbo"](np.linspace(0.08, 0.95, 12))


def visible_runs(segments: list[tuple], privacy: Privacy) -> list[tuple[int, list[tuple[float, float]]]]:
    """(month, points) polylines that join consecutive segments of one month.

    A segment is dropped when either end is hidden or its straight line crosses a
    hidden area, and the polyline breaks there. Few long polylines draw much
    faster and lighter than one line per segment.
    """
    runs: list[tuple[int, list[tuple[float, float]]]] = []
    points: list[tuple[float, float]] | None = None
    for lat1, lon1, lat2, lon2, month in segments:
        if (privacy.hidden(lat1, lon1) or privacy.hidden(lat2, lon2)
                or privacy.crosses((lat1, lon1), (lat2, lon2))):
            points = None
            continue
        if points is not None and runs[-1][0] == month and points[-1] == (lat1, lon1):
            points.append((lat2, lon2))
        else:
            points = [(lat1, lon1), (lat2, lon2)]
            runs.append((month, points))
    return runs


def render(result: NewRoads, year: int, privacy: Privacy):
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    runs = visible_runs(result.segments, privacy)
    latitudes = [lat for _, points in runs for lat, _ in points]
    lat0 = sum(latitudes) / len(latitudes) if latitudes else 0.0
    colors = month_colors()

    def lines(selected):
        return [np.array([year_metrics.project(lat, lon, lat0) for lat, lon in points])
                for _, points in selected]

    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 11.6), dpi=100)
        grid = fig.add_gridspec(2, 1, height_ratios=[4.3, 1], hspace=0.08,
                                top=0.98, bottom=0.04, left=0.03, right=0.97)
        ax = fig.add_subplot(grid[0])
        known = [run for run in runs if run[0] < 0]
        new = [run for run in runs if run[0] >= 0]
        ax.add_collection(LineCollection(lines(known), colors="#3d3d63", linewidths=0.7))
        ax.add_collection(LineCollection(lines(new), colors=[colors[month] for month, _ in new],
                                         linewidths=1.5))
        ax.autoscale()
        ax.set_aspect("equal")
        ax.margins(0.03)
        ax.axis("off")

        bars = fig.add_subplot(grid[1])
        km = [m / 1000 for m in result.new_by_month]
        bars.bar(range(12), km, color=colors, width=0.75)
        bars.set_xticks(range(12), [m[0] for m in year_metrics.MONTHS])
        bars.tick_params(labelsize=13)
        bars.set_yticks([])
        for spine in bars.spines.values():
            spine.set_visible(False)
        bars.set_title("New road km by month", fontsize=13, color=year_cards.hex_color(year_cards.GREY),
                       loc="left")
    body = year_cards.figure_to_image(fig)

    best = max(range(12), key=lambda m: result.new_by_month[m])
    stats = [
        year_cards.Stat(f"{result.share:.0%}", "of your distance on new roads"),
        year_cards.Stat(year_metrics.fmt_km(result.new_m), "of roads ridden for the first time"),
        year_cards.Stat(year_metrics.MONTHS[best] if result.new_m else "–",
                        "your biggest month for exploring"),
    ]
    masking = "Home area hidden." if privacy.active else "Tracks are not masked."
    return year_cards.render_card(
        "New Roads Atlas", year,
        subtitle="Roads you rode for the first time, colored by month. Grey roads you already knew.",
        body=body, stats=stats, attribution=f"Data: your Strava export. {masking}",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    # Only tracks need a hidden area; virtual-only years have nothing to draw and are skipped.
    if privacy.unresolved and year_metrics.start_positions(
            conn, year_metrics.year_rides(conn, year, tz, outdoor=True)):
        raise ValueError("No home area to hide: pass --home LAT,LON, or --privacy-radius 0 "
                         "to draw tracks unmasked")
    result = compute(conn, year, tz)
    return render(result, year, privacy) if result and result.total_m > 0 else None
