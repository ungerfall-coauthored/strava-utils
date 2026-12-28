"""Shared calculations for the year-in-review cards."""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
import statistics
from collections.abc import Iterable

import year_store
from year_privacy import haversine_m

COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def is_ride(activity: sqlite3.Row | dict) -> bool:
    return "ride" in f"{activity['type'] or ''} {activity['sport_type'] or ''}".lower()


def year_rides(conn: sqlite3.Connection, year: int, tz: dt.tzinfo,
               outdoor: bool = False) -> list[sqlite3.Row]:
    """Rides whose local start is in ``year``; ``outdoor`` drops virtual rides."""
    return [
        activity for activity in year_store.activities_in_year(conn, year, tz)
        if is_ride(activity) and not (outdoor and year_store.is_virtual(activity))
    ]


def points(conn: sqlite3.Connection, activity_id: int, need_position: bool = False) -> list[sqlite3.Row]:
    where = "AND lat IS NOT NULL AND lon IS NOT NULL" if need_position else ""
    return conn.execute(
        f"SELECT t, lat, lon, ele, dist, hr, power, cadence, temp FROM samples "
        f"WHERE activity_id = ? {where} ORDER BY t",
        (activity_id,),
    ).fetchall()


def project(lat: float, lon: float, lat0: float) -> tuple[float, float]:
    """Equirectangular kilometers around ``lat0``; good enough for a region."""
    return (lon * 111.32 * math.cos(math.radians(lat0)), lat * 110.574)


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    x = math.sin(dlon) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def compass_label(bearing: float) -> str:
    return COMPASS[round(bearing / 22.5) % 16]


def track_length_m(track: Iterable[tuple[float, float]]) -> float:
    total, previous = 0.0, None
    for point in track:
        if previous is not None:
            total += haversine_m(*previous, *point)
        previous = point
    return total


def fmt_km(meters: float) -> str:
    km = meters / 1000.0
    return f"{km:,.0f} km" if km >= 100 else f"{km:,.1f} km"


def fmt_hours(seconds: float) -> str:
    return f"{seconds / 3600:,.0f} h" if seconds >= 36000 else f"{seconds / 3600:,.1f} h"


def start_positions(conn: sqlite3.Connection, rides: Iterable) -> list[sqlite3.Row]:
    """The first recorded (lat, lon) of each of ``rides`` that has one."""
    return [
        row for row in (
            conn.execute("SELECT lat, lon FROM samples WHERE activity_id = ? AND lat IS NOT NULL "
                         "AND lon IS NOT NULL ORDER BY t LIMIT 1", (activity["id"],)).fetchone()
            for activity in rides
        ) if row
    ]


def reference_point(conn: sqlite3.Connection, rides: Iterable, home: tuple[float, float] | None
                    ) -> tuple[float, float] | None:
    """Home when known, else the median start of the outdoor ``rides`` (used for sun and bearings).

    Virtual rides are skipped because their positions are in a game world.
    """
    if home is not None:
        return home
    starts = start_positions(conn, (a for a in rides if not year_store.is_virtual(a)))
    if not starts:
        return None
    return statistics.median(p[0] for p in starts), statistics.median(p[1] for p in starts)


# ── Sun position (NOAA approximation, accurate to a few minutes) ─────────────

def _solar(day: dt.date) -> tuple[float, float]:
    """Equation of time (minutes) and solar declination (radians) on ``day``."""
    gamma = 2 * math.pi / 365 * (day.timetuple().tm_yday - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    return eqtime, decl


def _cos_sunrise_hour_angle(decl: float, lat: float) -> float:
    """Below -1 the sun never sets; above 1 it never rises."""
    phi = math.radians(lat)
    return (math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl))
            - math.tan(phi) * math.tan(decl))


def sun_times_utc(day: dt.date, lat: float, lon: float) -> tuple[dt.datetime, dt.datetime] | None:
    """Sunrise and sunset in UTC, or ``None`` during polar day or night (see :func:`sun_always_up`)."""
    eqtime, decl = _solar(day)
    cos_ha = _cos_sunrise_hour_angle(decl, lat)
    if not -1.0 <= cos_ha <= 1.0:
        return None
    ha = math.degrees(math.acos(cos_ha))
    midnight = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
    sunrise = midnight + dt.timedelta(minutes=720 - 4 * (lon + ha) - eqtime)
    sunset = midnight + dt.timedelta(minutes=720 - 4 * (lon - ha) - eqtime)
    return sunrise, sunset


def sun_always_up(day: dt.date, lat: float) -> bool:
    """Whether the sun stays above the horizon all day (polar day)."""
    return _cos_sunrise_hour_angle(_solar(day)[1], lat) < -1.0
