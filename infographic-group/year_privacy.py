"""Hide the area around the athlete's home before any track is drawn."""

from __future__ import annotations

import math
import sqlite3
from collections import Counter
from dataclasses import dataclass

DEFAULT_RADIUS_M = 1000.0
DEFAULT_CELL_M = 250.0
METERS_PER_DEG_LAT = 111_320.0


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return 6_371_000.0 * 2 * math.asin(math.sqrt(min(1.0, a)))


@dataclass(frozen=True)
class Home:
    lat: float
    lon: float
    endpoints: int


def detect_home(conn: sqlite3.Connection, cell_m: float = DEFAULT_CELL_M,
                min_endpoints: int = 3) -> Home | None:
    """Return the grid cell where most non-virtual activities start or end."""
    rows = conn.execute(
        """
        SELECT s.lat, s.lon, a.type, a.sport_type
        FROM samples s
        JOIN (
            SELECT activity_id, MIN(t) AS t0, MAX(t) AS t1
            FROM samples
            WHERE lat IS NOT NULL AND lon IS NOT NULL
            GROUP BY activity_id
        ) e ON e.activity_id = s.activity_id AND s.t IN (e.t0, e.t1)
        JOIN activities a ON a.id = s.activity_id
        WHERE s.lat IS NOT NULL AND s.lon IS NOT NULL
        """
    ).fetchall()
    endpoints = [
        (row["lat"], row["lon"]) for row in rows
        if "virtual" not in f"{row['type'] or ''} {row['sport_type'] or ''}".lower()
    ]
    if not endpoints:
        return None
    reference_lat = sum(lat for lat, _ in endpoints) / len(endpoints)
    lat_step = cell_m / METERS_PER_DEG_LAT
    lon_step = cell_m / (METERS_PER_DEG_LAT * max(math.cos(math.radians(reference_lat)), 0.01))

    def cell(point: tuple[float, float]) -> tuple[int, int]:
        return math.floor(point[0] / lat_step), math.floor(point[1] / lon_step)

    counts = Counter(cell(point) for point in endpoints)
    best, count = counts.most_common(1)[0]
    if count < min_endpoints:
        return None
    members = [point for point in endpoints if cell(point) == best]
    return Home(
        lat=sum(lat for lat, _ in members) / len(members),
        lon=sum(lon for _, lon in members) / len(members),
        endpoints=count,
    )


def parse_home(value: str) -> tuple[float, float]:
    try:
        lat_text, lon_text = value.split(",")
        lat, lon = float(lat_text), float(lon_text)
    except ValueError as exc:
        raise ValueError(f"Home must be 'LAT,LON', got {value!r}") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"Home is out of range: {value!r}")
    return lat, lon


@dataclass(frozen=True)
class Privacy:
    home: tuple[float, float] | None
    radius_m: float = DEFAULT_RADIUS_M

    @property
    def active(self) -> bool:
        return self.home is not None and self.radius_m > 0

    def hidden(self, lat: float, lon: float) -> bool:
        if not self.active:
            return False
        home_lat, home_lon = self.home
        # Cheap latitude check first; most points are far from home.
        if abs(lat - home_lat) * METERS_PER_DEG_LAT > self.radius_m:
            return False
        return haversine_m(home_lat, home_lon, lat, lon) <= self.radius_m

    def segments(self, points: list) -> list[list]:
        """Split a track into runs of visible points; each point starts with (lat, lon)."""
        runs: list[list] = []
        current: list = []
        for point in points:
            if self.hidden(point[0], point[1]):
                if current:
                    runs.append(current)
                    current = []
            else:
                current.append(point)
        if current:
            runs.append(current)
        return runs


def resolve_privacy(conn: sqlite3.Connection, home: str | None,
                    radius_m: float = DEFAULT_RADIUS_M) -> Privacy:
    if radius_m <= 0:
        return Privacy(home=None, radius_m=0)
    if home:
        return Privacy(home=parse_home(home), radius_m=radius_m)
    detected = detect_home(conn)
    return Privacy(home=(detected.lat, detected.lon) if detected else None, radius_m=radius_m)
