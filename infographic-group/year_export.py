"""Read a Strava bulk export: ``activities.csv`` plus the activity files.

The export comes from strava.com → Settings → My Account → "Download your
account". It is the athlete's own data, read from disk without the Strava API.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import html
import io
import math
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

# (t_seconds_from_file_start, lat, lon, ele, dist, hr, power, cadence, temp)
Sample = tuple

ACTIVITY_DATE_FORMATS = (
    "%b %d, %Y, %I:%M:%S %p",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
)
SUPPORTED_SUFFIXES = (".fit", ".gpx", ".tcx")
SEMICIRCLES_TO_DEG = 180.0 / 2**31


@dataclass
class ParsedFile:
    start_utc: dt.datetime | None
    samples: list[Sample] = field(default_factory=list)


# ── Export container ──────────────────────────────────────────────────────────

class ExportSource:
    """A Strava export as a ``.zip`` file or an extracted directory."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()
        self._zip: zipfile.ZipFile | None = None
        self._prefix = ""
        if self.path.is_file() and zipfile.is_zipfile(self.path):
            self._zip = zipfile.ZipFile(self.path)
            names = self._zip.namelist()
            csv_names = [n for n in names if PurePosixPath(n).name == "activities.csv"]
            if not csv_names:
                raise FileNotFoundError(f"No activities.csv inside {self.path}")
            self._prefix = str(PurePosixPath(min(csv_names, key=len)).parent)
            self._prefix = "" if self._prefix == "." else self._prefix + "/"
        elif self.path.is_dir():
            if not (self.path / "activities.csv").is_file():
                raise FileNotFoundError(f"No activities.csv in {self.path}")
        else:
            raise FileNotFoundError(f"Export not found: {self.path}")

    def read_bytes(self, relative: str) -> bytes | None:
        relative = relative.strip().lstrip("/")
        if not relative:
            return None
        if self._zip is not None:
            try:
                return self._zip.read(self._prefix + relative)
            except KeyError:
                return None
        target = self.path / relative
        return target.read_bytes() if target.is_file() else None

    def activities_csv_text(self) -> str:
        data = self.read_bytes("activities.csv")
        if data is None:
            raise FileNotFoundError("activities.csv is missing")
        return data.decode("utf-8-sig")

    def close(self) -> None:
        if self._zip is not None:
            self._zip.close()


# ── activities.csv ────────────────────────────────────────────────────────────

def _clean_header(name: str) -> str:
    # Some exports wrap untranslated headers in <span class="translation_missing">.
    return html.unescape(re.sub(r"<[^>]+>", "", name)).strip()


def _num(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip().replace(",", "")
    if not value:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _positive(value: str | None) -> float | None:
    number = _num(value)
    return number if number is not None and number > 0 else None


def _bool(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    return 1 if value.strip().lower() in ("true", "1", "yes") else 0


def parse_activity_date(value: str) -> dt.datetime:
    """Parse the export's ``Activity Date``, which is written in UTC."""
    value = value.strip()
    for fmt in ACTIVITY_DATE_FORMATS:
        try:
            return dt.datetime.strptime(value, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Unrecognized Activity Date: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def read_activities_csv(text: str) -> list[dict]:
    """Return one dict per activity with normalized names and SI units."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return []
    columns: dict[str, list[int]] = {}
    for index, name in enumerate(rows[0]):
        columns.setdefault(_clean_header(name), []).append(index)

    def cell(record: list[str], name: str, last: bool = False) -> str | None:
        indexes = columns.get(name)
        if not indexes:
            return None
        index = indexes[-1] if last else indexes[0]
        return record[index] if index < len(record) else None

    distance_columns = columns.get("Distance", [])
    activities = []
    for record in rows[1:]:
        if not record or not (cell(record, "Activity ID") or "").strip():
            continue
        # The export repeats some columns; the later copy holds precise SI values.
        distance = _num(cell(record, "Distance", last=True))
        if distance is not None and len(distance_columns) == 1:
            distance *= 1000.0  # older exports only have the kilometer column
        media = (cell(record, "Media") or "").strip()
        date_raw = (cell(record, "Activity Date") or "").strip()
        activities.append({
            "id": int(cell(record, "Activity ID")),
            "date_raw": date_raw,
            "start_utc": parse_activity_date(date_raw).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "name": cell(record, "Activity Name") or "",
            "type": (cell(record, "Activity Type") or "").strip(),
            "sport_type": (cell(record, "Sport Type") or "").strip() or None,
            "elapsed_s": _num(cell(record, "Elapsed Time", last=True)),
            "moving_s": _num(cell(record, "Moving Time")),
            "distance_m": distance,
            "elev_gain_m": _num(cell(record, "Elevation Gain")),
            "avg_hr": _positive(cell(record, "Average Heart Rate")),
            "max_hr": _positive(cell(record, "Max Heart Rate", last=True)),
            "avg_watts": _positive(cell(record, "Average Watts")),
            "weighted_watts": _positive(cell(record, "Weighted Average Power")),
            "max_watts": _positive(cell(record, "Max Watts")),
            "calories": _num(cell(record, "Calories")),
            "avg_temp": _num(cell(record, "Average Temperature")),
            "gear": (cell(record, "Activity Gear") or "").strip() or None,
            "commute": _bool(cell(record, "Commute", last=True)),
            "relative_effort": _num(cell(record, "Relative Effort", last=True)),
            "training_load": _num(cell(record, "Training Load")),
            "weather_temp": _num(cell(record, "Weather Temperature")),
            "wind_speed": _num(cell(record, "Wind Speed")),
            "wind_gust": _num(cell(record, "Wind Gust")),
            "wind_bearing": _num(cell(record, "Wind Bearing")),
            "precipitation": _num(cell(record, "Precipitation Intensity")),
            "sunrise_raw": (cell(record, "Sunrise Time") or "").strip() or None,
            "sunset_raw": (cell(record, "Sunset Time") or "").strip() or None,
            "newly_explored_m": _num(cell(record, "Newly Explored Distance")),
            "filename": (cell(record, "Filename") or "").strip() or None,
            "media_count": len([m for m in media.split("|") if m.strip()]) if media else 0,
        })
    return activities


# ── Activity files ────────────────────────────────────────────────────────────

def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6_371_000.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2)
    return radius * 2 * math.asin(math.sqrt(min(1.0, a)))


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _float(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        value = float(text.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _finish(points: list[tuple], min_interval: float) -> ParsedFile:
    """Convert (datetime, lat, lon, ele, dist, hr, power, cad, temp) to samples."""
    points = [p for p in points if p[0] is not None]
    if not points:
        return ParsedFile(start_utc=None)
    points.sort(key=lambda p: p[0])
    start = points[0][0]
    samples: list[Sample] = []
    computed = 0.0
    previous_position = None
    last_kept = None
    for when, lat, lon, ele, dist, hr, power, cad, temp in points:
        if lat is not None and lon is not None:
            if previous_position is not None:
                computed += _haversine_m(*previous_position, lat, lon)
            previous_position = (lat, lon)
        t = (when - start).total_seconds()
        if last_kept is not None and t - last_kept < min_interval:
            continue
        last_kept = t
        samples.append((t, lat, lon, ele, dist if dist is not None else computed,
                        hr, power, cad, temp))
    return ParsedFile(start_utc=start, samples=samples)


def _parse_fit(data: bytes, min_interval: float) -> ParsedFile:
    import fitdecode

    points = []
    try:
        with fitdecode.FitReader(io.BytesIO(data),
                                 check_crc=fitdecode.CrcCheck.DISABLED) as reader:
            for frame in reader:
                if not isinstance(frame, fitdecode.FitDataMessage) or frame.name != "record":
                    continue
                points.append(_fit_point(frame))
    except fitdecode.FitError:
        # Keep the records before a truncated or corrupt tail.
        if not points:
            raise
    return _finish(points, min_interval)


def _fit_point(frame) -> tuple:
    def value(*names):
        for name in names:
            if frame.has_field(name):
                found = frame.get_value(name)
                if found is not None:
                    return found
        return None

    when = value("timestamp")
    if isinstance(when, dt.datetime) and when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    lat = value("position_lat")
    lon = value("position_long")
    if lat is not None and lon is not None:
        lat, lon = lat * SEMICIRCLES_TO_DEG, lon * SEMICIRCLES_TO_DEG
    else:
        lat = lon = None
    return (
        when if isinstance(when, dt.datetime) else None,
        lat, lon,
        value("enhanced_altitude", "altitude"),
        value("distance"),
        value("heart_rate"),
        value("power"),
        value("cadence"),
        value("temperature"),
    )


def _parse_time(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    text = text.strip().replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _extension_values(element: ET.Element | None) -> dict[str, float]:
    values: dict[str, float] = {}
    if element is None:
        return values
    for child in element.iter():
        name = _local(child.tag).lower()
        number = _float(child.text)
        if number is not None and name not in values:
            values[name] = number
    return values


def _first(values: dict[str, float], *names: str) -> float | None:
    for name in names:
        if name in values:
            return values[name]
    return None


def _parse_gpx(data: bytes, min_interval: float) -> ParsedFile:
    root = ET.fromstring(data.lstrip())
    points = []
    for trkpt in root.iter():
        if _local(trkpt.tag) != "trkpt":
            continue
        children = {_local(c.tag): c for c in trkpt}
        ext = _extension_values(children.get("extensions"))
        points.append((
            _parse_time(children["time"].text if "time" in children else None),
            _float(trkpt.get("lat")), _float(trkpt.get("lon")),
            _float(children["ele"].text) if "ele" in children else None,
            None,
            _first(ext, "hr", "heartrate"),
            _first(ext, "power", "watts"),
            _first(ext, "cad", "cadence"),
            _first(ext, "atemp", "temp"),
        ))
    return _finish(points, min_interval)


def _parse_tcx(data: bytes, min_interval: float) -> ParsedFile:
    # Strava's TCX export can start with whitespace before the XML declaration.
    root = ET.fromstring(data.lstrip())
    points = []
    for trackpoint in root.iter():
        if _local(trackpoint.tag) != "Trackpoint":
            continue
        fields: dict[str, ET.Element] = {}
        for child in trackpoint.iter():
            fields.setdefault(_local(child.tag), child)
        hr_element = fields.get("HeartRateBpm")
        hr = None
        if hr_element is not None:
            hr = next((_float(c.text) for c in hr_element if _local(c.tag) == "Value"), None)
        points.append((
            _parse_time(fields["Time"].text if "Time" in fields else None),
            _float(fields["LatitudeDegrees"].text) if "LatitudeDegrees" in fields else None,
            _float(fields["LongitudeDegrees"].text) if "LongitudeDegrees" in fields else None,
            _float(fields["AltitudeMeters"].text) if "AltitudeMeters" in fields else None,
            _float(fields["DistanceMeters"].text) if "DistanceMeters" in fields else None,
            hr,
            _float(fields["Watts"].text) if "Watts" in fields else None,
            _float(fields["Cadence"].text) if "Cadence" in fields else None,
            None,
        ))
    return _finish(points, min_interval)


def parse_activity_file(name: str, data: bytes, min_interval: float = 1.0) -> ParsedFile:
    """Parse a FIT, GPX, or TCX file (optionally gzipped) into samples."""
    lowered = name.lower()
    if lowered.endswith(".gz"):
        data = gzip.decompress(data)
        lowered = lowered[:-3]
    if lowered.endswith(".fit"):
        return _parse_fit(data, min_interval)
    if lowered.endswith(".gpx"):
        return _parse_gpx(data, min_interval)
    if lowered.endswith(".tcx"):
        return _parse_tcx(data, min_interval)
    raise ValueError(f"Unsupported activity file: {name}")


def is_supported_file(name: str | None) -> bool:
    if not name:
        return False
    lowered = name.lower()
    if lowered.endswith(".gz"):
        lowered = lowered[:-3]
    return lowered.endswith(SUPPORTED_SUFFIXES)
