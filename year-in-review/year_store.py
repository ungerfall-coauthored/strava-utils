"""SQLite store for the athlete's own Strava export.

The database lives outside the repository by default because it holds the
athlete's full GPS history. Override the location with ``--db`` or the
``STRAVA_UTILS_DB`` environment variable.
"""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ACTIVITY_COLUMNS = (
    "id", "date_raw", "start_utc", "file_start_utc", "name", "type", "sport_type",
    "elapsed_s", "moving_s", "distance_m", "elev_gain_m", "avg_hr", "max_hr",
    "avg_watts", "weighted_watts", "max_watts", "calories", "avg_temp", "gear",
    "commute", "relative_effort", "training_load", "weather_temp", "wind_speed",
    "wind_gust", "wind_bearing", "precipitation", "sunrise_raw", "sunset_raw",
    "newly_explored_m", "filename", "media_count", "sample_count",
)
SAMPLE_COLUMNS = ("t", "lat", "lon", "ele", "dist", "hr", "power", "cadence", "temp")

SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (
    id               INTEGER PRIMARY KEY,
    date_raw         TEXT,
    start_utc        TEXT NOT NULL,
    file_start_utc   TEXT,
    name             TEXT,
    type             TEXT,
    sport_type       TEXT,
    elapsed_s        REAL,
    moving_s         REAL,
    distance_m       REAL,
    elev_gain_m      REAL,
    avg_hr           REAL,
    max_hr           REAL,
    avg_watts        REAL,
    weighted_watts   REAL,
    max_watts        REAL,
    calories         REAL,
    avg_temp         REAL,
    gear             TEXT,
    commute          INTEGER,
    relative_effort  REAL,
    training_load    REAL,
    weather_temp     REAL,
    wind_speed       REAL,
    wind_gust        REAL,
    wind_bearing     REAL,
    precipitation    REAL,
    sunrise_raw      TEXT,
    sunset_raw       TEXT,
    newly_explored_m REAL,
    filename         TEXT,
    media_count      INTEGER,
    sample_count     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS activities_start ON activities(start_utc);
CREATE TABLE IF NOT EXISTS samples (
    activity_id INTEGER NOT NULL,
    t           REAL NOT NULL,
    lat         REAL,
    lon         REAL,
    ele         REAL,
    dist        REAL,
    hr          REAL,
    power       REAL,
    cadence     REAL,
    temp        REAL
);
CREATE INDEX IF NOT EXISTS samples_activity ON samples(activity_id, t);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def default_db_path() -> Path:
    override = os.environ.get("STRAVA_UTILS_DB")
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "strava-utils" / "strava-export.db"


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    path = default_db_path() if path is None else Path(path).expanduser()
    in_memory = str(path) == ":memory:"
    if not in_memory:
        # The database holds the athlete's GPS history, so new files are private.
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    if not in_memory:
        conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def upsert_activity(conn: sqlite3.Connection, activity: dict) -> None:
    columns = [c for c in ACTIVITY_COLUMNS if c in activity and c != "sample_count"]
    placeholders = ", ".join(f":{c}" for c in columns)
    updates = ", ".join(f"{c}=excluded.{c}" for c in columns if c != "id")
    conn.execute(
        f"INSERT INTO activities ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT(id) DO UPDATE SET {updates}",
        {c: activity[c] for c in columns},
    )


def replace_samples(conn: sqlite3.Connection, activity_id: int,
                    file_start: dt.datetime | None, samples: list[tuple]) -> None:
    conn.execute("DELETE FROM samples WHERE activity_id = ?", (activity_id,))
    conn.executemany(
        f"INSERT INTO samples (activity_id, {', '.join(SAMPLE_COLUMNS)}) "
        f"VALUES (?, {', '.join('?' for _ in SAMPLE_COLUMNS)})",
        [(activity_id, *sample) for sample in samples],
    )
    conn.execute(
        "UPDATE activities SET sample_count = ?, file_start_utc = ? WHERE id = ?",
        (len(samples), file_start.strftime(UTC_FORMAT) if file_start else None, activity_id),
    )


def remove_activities_except(conn: sqlite3.Connection, keep: Iterable[int]) -> int:
    """Delete every activity not in ``keep``, with its samples; return how many were deleted."""
    keep = set(keep)
    stale = [(row[0],) for row in conn.execute("SELECT id FROM activities").fetchall()
             if row[0] not in keep]
    conn.executemany("DELETE FROM samples WHERE activity_id = ?", stale)
    conn.executemany("DELETE FROM activities WHERE id = ?", stale)
    return len(stale)


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


# ── Time zones ────────────────────────────────────────────────────────────────

def _system_timezone() -> str | None:
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return None
    marker = "zoneinfo/"
    return target.split(marker, 1)[1] if marker in target else None


def resolve_timezone(name: str | None = None) -> ZoneInfo:
    """Return the time zone for local times: argument, $STRAVA_UTILS_TZ, system, UTC."""
    key = name or os.environ.get("STRAVA_UTILS_TZ") or _system_timezone() or "UTC"
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown time zone: {key!r}") from exc


def _parse_utc(value: str) -> dt.datetime:
    return dt.datetime.strptime(value, UTC_FORMAT).replace(tzinfo=dt.timezone.utc)


def start_utc(activity: sqlite3.Row | dict) -> dt.datetime:
    """Start time in UTC from ``activities.csv``, as Strava shows it."""
    return _parse_utc(activity["start_utc"])


def samples_start_utc(activity: sqlite3.Row | dict) -> dt.datetime:
    """Time of the activity file's first sample; sample ``t`` values count from it.

    Year and date logic uses :func:`start_utc` instead, because device clocks
    can stamp a file with a wrong date.
    """
    return _parse_utc(activity["file_start_utc"] or activity["start_utc"])


def local_start(activity: sqlite3.Row | dict, tz: dt.tzinfo) -> dt.datetime:
    return start_utc(activity).astimezone(tz)


# ── Queries ───────────────────────────────────────────────────────────────────

def is_virtual(activity: sqlite3.Row | dict) -> bool:
    kinds = f"{activity['type'] or ''} {activity['sport_type'] or ''}".lower()
    return "virtual" in kinds


def activities_in_year(conn: sqlite3.Connection, year: int, tz: dt.tzinfo,
                       types: set[str] | None = None) -> list[sqlite3.Row]:
    """Activities whose local start date falls in ``year``, oldest first."""
    lower = dt.datetime(year - 1, 12, 30, tzinfo=dt.timezone.utc).strftime(UTC_FORMAT)
    upper = dt.datetime(year + 1, 1, 2, tzinfo=dt.timezone.utc).strftime(UTC_FORMAT)
    rows = conn.execute(
        "SELECT * FROM activities WHERE start_utc >= ? AND start_utc < ? ORDER BY start_utc",
        (lower, upper),
    ).fetchall()
    selected = []
    for row in rows:
        if local_start(row, tz).year != year:
            continue
        if types and row["type"] not in types and row["sport_type"] not in types:
            continue
        selected.append(row)
    return selected


def samples(conn: sqlite3.Connection, activity_id: int) -> list[sqlite3.Row]:
    """All samples of an activity, unmasked; hide positions with ``year_privacy`` before drawing."""
    return conn.execute(
        f"SELECT {', '.join(SAMPLE_COLUMNS)} FROM samples WHERE activity_id = ? ORDER BY t",
        (activity_id,),
    ).fetchall()


def track(conn: sqlite3.Connection, activity_id: int) -> list[tuple[float, float]]:
    """Raw (lat, lon) positions; draw only the runs from ``Privacy.segments``."""
    return [
        (row["lat"], row["lon"])
        for row in conn.execute(
            "SELECT lat, lon FROM samples WHERE activity_id = ? AND lat IS NOT NULL "
            "AND lon IS NOT NULL ORDER BY t",
            (activity_id,),
        )
    ]
