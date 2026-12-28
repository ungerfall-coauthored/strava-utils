"""Hide the places where the athlete's activities start and end before tracks are drawn.

Every frequent start or end place (home, work, a regular meeting point) gets a
hidden disc that covers ``radius_m`` around it. The disc is wider than that, and
its center is moved away from the place by a random offset that a secret in the
database keeps stable, so the gap in the tracks is not centered on the place.
"""

from __future__ import annotations

import functools
import hashlib
import hmac
import math
import secrets
import sqlite3
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import year_store

DEFAULT_RADIUS_M = 1000.0
DEFAULT_CELL_M = 250.0
EARTH_RADIUS_M = 6_371_000.0
METERS_PER_DEG_LAT = EARTH_RADIUS_M * math.pi / 180
# A hidden disc's center lies up to this share of the radius away from its place.
OFFSET_SHARE = 0.5
SEED_KEY = "privacy_seed"


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return EARTH_RADIUS_M * 2 * math.asin(math.sqrt(min(1.0, a)))


def destination(lat: float, lon: float, bearing_deg: float, meters: float) -> tuple[float, float]:
    lat1, lon1 = math.radians(lat), math.radians(lon)
    bearing = math.radians(bearing_deg)
    angular = meters / EARTH_RADIUS_M
    lat2 = math.asin(math.sin(lat1) * math.cos(angular)
                     + math.cos(lat1) * math.sin(angular) * math.cos(bearing))
    lon2 = lon1 + math.atan2(math.sin(bearing) * math.sin(angular) * math.cos(lat1),
                             math.cos(angular) - math.sin(lat1) * math.sin(lat2))
    return math.degrees(lat2), math.degrees(lon2)


@dataclass(frozen=True)
class Home:
    lat: float
    lon: float
    endpoints: int


def _endpoints(conn: sqlite3.Connection) -> list[tuple[float, float]]:
    """First and last positions of every non-virtual activity."""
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
    return [
        (row["lat"], row["lon"]) for row in rows
        if "virtual" not in f"{row['type'] or ''} {row['sport_type'] or ''}".lower()
    ]


def detect_places(conn: sqlite3.Connection, cell_m: float = DEFAULT_CELL_M,
                  min_endpoints: int = 3) -> list[Home]:
    """Places where at least ``min_endpoints`` activities start or end, busiest first.

    Endpoints are counted in ``cell_m`` grid cells. A place takes the 3×3 block of
    cells around the busiest remaining cell, so a place on a cell border is not
    split, and sits at the median of the block's endpoints.
    """
    endpoints = _endpoints(conn)
    if not endpoints:
        return []
    reference_lat = sum(lat for lat, _ in endpoints) / len(endpoints)
    lat_step = cell_m / METERS_PER_DEG_LAT
    lon_step = lat_step / max(math.cos(math.radians(reference_lat)), 0.01)
    cells: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for lat, lon in endpoints:
        cells[math.floor(lat / lat_step), math.floor(lon / lon_step)].append((lat, lon))

    def block(cell: tuple[int, int]) -> list[tuple[int, int]]:
        return [(cell[0] + i, cell[1] + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]

    places: list[Home] = []
    while cells:
        best = max(cells, key=lambda c: (sum(len(cells.get(n, ())) for n in block(c)),
                                         len(cells[c])))
        members = [point for n in block(best) for point in cells.pop(n, ())]
        if len(members) < min_endpoints:
            break
        places.append(Home(lat=statistics.median(lat for lat, _ in members),
                           lon=statistics.median(lon for _, lon in members),
                           endpoints=len(members)))
    return places


def detect_home(conn: sqlite3.Connection, cell_m: float = DEFAULT_CELL_M,
                min_endpoints: int = 3) -> Home | None:
    """The busiest place from :func:`detect_places`, usually home."""
    places = detect_places(conn, cell_m, min_endpoints)
    return places[0] if places else None


def parse_home(value: str) -> tuple[float, float]:
    try:
        lat_text, lon_text = value.split(",")
        lat, lon = float(lat_text), float(lon_text)
    except ValueError as exc:
        raise ValueError(f"Home must be 'LAT,LON', got {value!r}") from exc
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"Home is out of range: {value!r}")
    return lat, lon


def _passes_within(center: tuple[float, float], a: tuple, b: tuple, radius_m: float) -> bool:
    """Whether segment a–b comes within ``radius_m`` of ``center`` between its two ends."""
    scale = METERS_PER_DEG_LAT * math.cos(math.radians(center[0]))
    ax, ay = (a[1] - center[1]) * scale, (a[0] - center[0]) * METERS_PER_DEG_LAT
    bx, by = (b[1] - center[1]) * scale, (b[0] - center[0]) * METERS_PER_DEG_LAT
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    share = -(ax * dx + ay * dy) / length2 if length2 else 0.0
    # The ends are known to be visible, so only a point strictly between them matters.
    return 0.0 < share < 1.0 and math.hypot(ax + share * dx, ay + share * dy) <= radius_m


@dataclass(frozen=True)
class Privacy:
    """Hidden discs of ``radius_m`` around ``home`` and around each of ``others``."""

    home: tuple[float, float] | None
    radius_m: float = DEFAULT_RADIUS_M
    others: tuple[tuple[float, float], ...] = ()

    @functools.cached_property
    def centers(self) -> tuple[tuple[float, float], ...]:
        if self.radius_m <= 0:
            return ()
        return tuple(center for center in (self.home, *self.others) if center is not None)

    @functools.cached_property
    def _boxes(self) -> tuple[tuple[float, float, float, float, float], ...]:
        """(lat, lon, south, north, longitude half-width) that safely enclose each disc."""
        lat_band = self.radius_m / METERS_PER_DEG_LAT * 1.01
        return tuple(
            (lat, lon, lat - lat_band, lat + lat_band,
             lat_band / max(math.cos(math.radians(lat)), 0.01))
            for lat, lon in self.centers
        )

    @property
    def active(self) -> bool:
        return bool(self.centers)

    @property
    def unresolved(self) -> bool:
        """Masking was requested (``radius_m`` > 0) but there is no place to hide."""
        return self.radius_m > 0 and not self.centers

    def hidden(self, lat: float, lon: float) -> bool:
        for center_lat, center_lon, south, north, _ in self._boxes:
            # Cheap latitude check first; most points are far from every place.
            if not south <= lat <= north:
                continue
            if haversine_m(center_lat, center_lon, lat, lon) <= self.radius_m:
                return True
        return False

    def crosses(self, a: tuple, b: tuple) -> bool:
        """Whether the straight line between visible points ``a`` and ``b`` enters a hidden disc."""
        for center_lat, center_lon, south, north, lon_band in self._boxes:
            if (a[0] > north and b[0] > north) or (a[0] < south and b[0] < south):
                continue
            west, east = center_lon - lon_band, center_lon + lon_band
            if (a[1] > east and b[1] > east) or (a[1] < west and b[1] < west):
                continue
            if _passes_within((center_lat, center_lon), a, b, self.radius_m):
                return True
        return False

    def segments(self, points: list) -> list[list]:
        """Split a track into runs of visible points; each point starts with (lat, lon).

        A run also ends where the line to the next visible point would cross a
        hidden disc, for example over a gap in the recording.
        """
        runs: list[list] = []
        current: list = []
        for point in points:
            if self.hidden(point[0], point[1]):
                if current:
                    runs.append(current)
                    current = []
                continue
            if current and self.crosses(current[-1], point):
                runs.append(current)
                current = []
            current.append(point)
        if current:
            runs.append(current)
        return runs


def privacy_seed(conn: sqlite3.Connection) -> bytes:
    """Random secret, kept in the database, that places the hidden discs."""
    seed = year_store.get_meta(conn, SEED_KEY)
    if seed is None:
        seed = secrets.token_hex(16)
        with conn:
            year_store.set_meta(conn, SEED_KEY, seed)
    return bytes.fromhex(seed)


def hidden_center(place: tuple[float, float], radius_m: float, seed: bytes) -> tuple[float, float]:
    """Center of the disc that hides ``place``, up to ``OFFSET_SHARE * radius_m`` away from it."""
    # Rounding keeps the disc in place when a re-detected place moves by a few meters.
    message = f"{place[0]:.2f},{place[1]:.2f}".encode()
    digest = hmac.new(seed, message, hashlib.sha256).digest()
    bearing = int.from_bytes(digest[:8], "big") / 2**64 * 360.0
    # The square root spreads the centers evenly over the offset disc.
    distance = math.sqrt(int.from_bytes(digest[8:16], "big") / 2**64) * OFFSET_SHARE * radius_m
    return destination(place[0], place[1], bearing, distance)


def resolve_privacy(conn: sqlite3.Connection, home: str | Sequence[str] | None,
                    radius_m: float = DEFAULT_RADIUS_M) -> Privacy:
    """Hide ``radius_m`` around each ``home`` ('LAT,LON') or else around every detected place.

    Each disc has radius ``radius_m * (1 + OFFSET_SHARE)`` around a center from
    :func:`hidden_center`, so it covers ``radius_m`` around its place without
    being centered on it.
    """
    if radius_m <= 0:
        return Privacy(home=None, radius_m=0)
    if isinstance(home, str):
        home = [home]
    places = ([parse_home(value) for value in home] if home
              else [(place.lat, place.lon) for place in detect_places(conn)])
    if not places:
        return Privacy(home=None, radius_m=radius_m)
    seed = privacy_seed(conn)
    centers = [hidden_center(place, radius_m, seed) for place in places]
    return Privacy(home=centers[0], radius_m=radius_m * (1 + OFFSET_SHARE),
                   others=tuple(centers[1:]))
