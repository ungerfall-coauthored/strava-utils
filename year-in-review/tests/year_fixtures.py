"""Synthetic Strava bulk export for tests (made-up places, no personal data)."""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import math
import zipfile
from pathlib import Path

HOME = (45.0, 7.0)
FIXTURES = Path(__file__).parent / "fixtures"
FIT_FIXTURE = FIXTURES / "synthetic_ride.fit"
UTC = dt.timezone.utc

HEADER = [
    "Activity ID", "Activity Date", "Activity Name", "Activity Type", "Activity Description",
    "Elapsed Time", "Distance", "Max Heart Rate", "Relative Effort", "Commute",
    "Activity Private Note", "Activity Gear", "Filename", "Athlete Weight", "Bike Weight",
    "Elapsed Time", "Moving Time", "Distance", "Max Speed", "Average Speed", "Elevation Gain",
    "Elevation Loss", "Max Heart Rate", "Average Heart Rate", "Max Watts", "Average Watts",
    "Calories", "Max Temperature", "Average Temperature", "Relative Effort",
    '<span class="translation_missing" title="translation missing: en-US.lib.export'
    '.portability_exporter.activities.horton_values.start_time">Start Time</span>',
    "Weighted Average Power", "Commute", "Weather Temperature", "Wind Speed", "Wind Gust",
    "Wind Bearing", "Precipitation Intensity", "Sunrise Time", "Sunset Time",
    "Newly Explored Distance", "Sport Type", "Training Load", "Media",
]

# id: (UTC start, name, type, sport type, file, bearing°, out km, climb m, gear, commute)
ACTIVITIES = {
    101: (dt.datetime(2026, 3, 14, 7, 0, tzinfo=UTC), "Spring hills", "Ride", "Ride",
          "activities/101.gpx", 90, 10, 400, "Road Bike", False),
    102: (dt.datetime(2026, 7, 5, 5, 30, tzinfo=UTC), "Summer north", "Ride", "Ride",
          "activities/102.tcx.gz", 0, 12, 150, "Road Bike", True),
    103: (dt.datetime(2025, 9, 10, 6, 0, tzinfo=UTC), "Last year east", "Ride",
          "MountainBikeRide", "activities/103.fit.gz", 90, 6, 120, "Trail Bike", False),
    104: (dt.datetime(2026, 2, 1, 16, 0, tzinfo=UTC), "Gym", "Crossfit", "Crossfit",
          "", None, 0, 0, None, False),
    105: (dt.datetime(2026, 1, 10, 18, 0, tzinfo=UTC), "Zwift", "Virtual Ride", "VirtualRide",
          "activities/105.gpx", 45, 4, 20, "Road Bike", False),
    106: (dt.datetime(2025, 12, 31, 22, 30, tzinfo=UTC), "New Year spin", "Ride", "Ride",
          "activities/106.gpx", 180, 5, 50, "Road Bike", False),
    107: (dt.datetime(2026, 5, 1, 8, 0, tzinfo=UTC), "Lost file", "Ride", "Ride",
          "activities/107.gpx", 270, 3, 10, "Road Bike", False),
}
MISSING = {107}
VIRTUAL_ORIGIN = (-11.6, 166.9)


def destination(origin: tuple[float, float], bearing_deg: float, meters: float) -> tuple[float, float]:
    lat1, lon1 = map(math.radians, origin)
    bearing = math.radians(bearing_deg)
    angular = meters / 6_371_000.0
    lat2 = math.asin(math.sin(lat1) * math.cos(angular)
                     + math.cos(lat1) * math.sin(angular) * math.cos(bearing))
    lon2 = lon1 + math.atan2(math.sin(bearing) * math.sin(angular) * math.cos(lat1),
                             math.cos(angular) - math.sin(lat1) * math.sin(lat2))
    return math.degrees(lat2), math.degrees(lon2)


def synthetic_track(start: dt.datetime, bearing_deg: float, out_km: float, climb_m: float,
                    origin: tuple[float, float] = HOME, step_s: int = 5,
                    speed_kmh: float = 25.0) -> list[dict]:
    """Out-and-back ride from ``origin`` with a climb that peaks at the turnaround."""
    total_km = 2 * out_km
    count = int(total_km / speed_kmh * 3600 // step_s) + 1
    points = []
    for index in range(count):
        seconds = index * step_s
        done_km = min(seconds / 3600 * speed_kmh, total_km)
        along_km = done_km if done_km <= out_km else total_km - done_km
        lat, lon = destination(origin, bearing_deg, along_km * 1000)
        share = along_km / out_km if out_km else 0.0
        power = 0.0 if index % 50 == 0 else 180.0 + 60.0 * share
        points.append({
            "time": start + dt.timedelta(seconds=seconds),
            "lat": lat, "lon": lon,
            "ele": 200.0 + climb_m * math.sin(math.pi / 2 * share),
            "dist": done_km * 1000.0,
            "hr": 120.0 + 30.0 * share,
            "power": power,
            "cadence": 0.0 if power == 0 else 85.0,
            "temp": 12.0,
        })
    return points


def track_for(activity_id: int) -> list[dict]:
    start, _, _, _, _, bearing, out_km, climb, *_ = ACTIVITIES[activity_id]
    origin = VIRTUAL_ORIGIN if activity_id == 105 else HOME
    return synthetic_track(start, bearing, out_km, climb, origin=origin)


def gpx_bytes(points: list[dict]) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx creator="synthetic" version="1.1" xmlns="http://www.topografix.com/GPX/1/1" '
        'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">',
        "<trk><name>synthetic</name><trkseg>",
    ]
    for p in points:
        parts.append(
            f'<trkpt lat="{p["lat"]:.7f}" lon="{p["lon"]:.7f}"><ele>{p["ele"]:.1f}</ele>'
            f'<time>{p["time"]:%Y-%m-%dT%H:%M:%SZ}</time><extensions>'
            f'<power>{p["power"]:.0f}</power><gpxtpx:TrackPointExtension>'
            f'<gpxtpx:atemp>{p["temp"]:.0f}</gpxtpx:atemp><gpxtpx:hr>{p["hr"]:.0f}</gpxtpx:hr>'
            f'<gpxtpx:cad>{p["cadence"]:.0f}</gpxtpx:cad></gpxtpx:TrackPointExtension>'
            "</extensions></trkpt>"
        )
    parts.append("</trkseg></trk></gpx>")
    return "\n".join(parts).encode()


def tcx_bytes(points: list[dict]) -> bytes:
    parts = [
        '        <?xml version="1.0" encoding="UTF-8"?>',
        '<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2" '
        'xmlns:ns3="http://www.garmin.com/xmlschemas/ActivityExtension/v2">',
        '<Activities><Activity Sport="Biking"><Lap><Track>',
    ]
    for p in points:
        parts.append(
            f'<Trackpoint><Time>{p["time"]:%Y-%m-%dT%H:%M:%SZ}</Time><Position>'
            f'<LatitudeDegrees>{p["lat"]:.7f}</LatitudeDegrees>'
            f'<LongitudeDegrees>{p["lon"]:.7f}</LongitudeDegrees></Position>'
            f'<AltitudeMeters>{p["ele"]:.1f}</AltitudeMeters>'
            f'<DistanceMeters>{p["dist"]:.1f}</DistanceMeters>'
            f'<HeartRateBpm><Value>{p["hr"]:.0f}</Value></HeartRateBpm>'
            f'<Cadence>{p["cadence"]:.0f}</Cadence>'
            f'<Extensions><ns3:TPX><ns3:Watts>{p["power"]:.0f}</ns3:Watts></ns3:TPX></Extensions>'
            "</Trackpoint>"
        )
    parts.append("</Track></Lap></Activity></Activities></TrainingCenterDatabase>")
    return "\n".join(parts).encode()


def _activity_date(when: dt.datetime) -> str:
    # Matches the export, e.g. "Dec 31, 2025, 10:30:00 PM" (UTC, unpadded day and hour).
    return f"{when:%b} {when.day}, {when.year}, {int(when.strftime('%I'))}:{when:%M:%S %p}"


def activities_csv() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    for activity_id, (start, name, kind, sport, filename, _, out_km, climb, gear,
                      commute) in ACTIVITIES.items():
        has_track = bool(filename)
        meters = 2 * out_km * 1000.0
        elapsed = meters / 25_000 * 3600 if has_track else 3600.0
        values: dict[str, list[str]] = {
            "Activity ID": [str(activity_id)],
            "Activity Date": [_activity_date(start)],
            "Activity Name": [name],
            "Activity Type": [kind],
            "Elapsed Time": [str(round(elapsed)), f"{elapsed:.1f}"],
            "Distance": [f"{meters / 1000:.2f}", f"{meters:.1f}"],
            "Max Heart Rate": ["150", "150.0"],
            "Relative Effort": ["40", "40.0"],
            "Commute": ["false", "true" if commute else "false"],
            "Activity Gear": [gear or ""],
            "Filename": [filename],
            "Moving Time": [f"{elapsed * 0.95:.1f}"],
            "Elevation Gain": [f"{climb:.1f}"],
            "Average Heart Rate": ["135.0" if has_track else "0"],
            "Average Watts": ["200.0" if has_track else ""],
            "Weighted Average Power": ["210.0" if has_track else ""],
            "Average Temperature": ["12" if has_track else ""],
            "Weather Temperature": ["11.5"],
            "Wind Speed": ["3.2"],
            "Wind Bearing": ["270"],
            "Newly Explored Distance": ["1500.0" if activity_id == 101 else ""],
            "Sport Type": [sport],
            "Training Load": ["55"],
            "Media": ["media/a.jpg|media/b.jpg" if activity_id == 102 else ""],
        }
        used: dict[str, int] = {}
        row = []
        for column in HEADER:
            options = values.get(column, [""])
            index = used.get(column, 0)
            row.append(options[min(index, len(options) - 1)])
            used[column] = index + 1
        writer.writerow(row)
    return buffer.getvalue()


def export_files() -> dict[str, bytes]:
    files = {"activities.csv": activities_csv().encode()}
    for activity_id, details in ACTIVITIES.items():
        filename = details[4]
        if not filename or activity_id in MISSING:
            continue
        if filename.endswith(".fit.gz"):
            files[filename] = gzip.compress(FIT_FIXTURE.read_bytes())
        elif filename.endswith(".tcx.gz"):
            files[filename] = gzip.compress(tcx_bytes(track_for(activity_id)))
        else:
            files[filename] = gpx_bytes(track_for(activity_id))
    return files


def write_export(root: Path, as_zip: bool = False) -> Path:
    """Write the export as a folder, or as a zip with a top-level folder like Strava's."""
    files = export_files()
    if as_zip:
        path = root / "export.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(f"export_12345/{name}", data)
        return path
    folder = root / "export"
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return folder


def add_straight_ride(conn, activity_id: int, start: tuple[float, float],
                      end: tuple[float, float], count: int = 100) -> None:
    """Store a ride along a straight line from ``start`` to ``end``, sampled every 10 s."""
    import year_store

    year_store.upsert_activity(conn, {"id": activity_id, "start_utc": "2026-04-01T07:00:00Z",
                                      "type": "Ride", "sport_type": "Ride"})
    samples = [(index * 10.0,
                start[0] + (end[0] - start[0]) * index / (count - 1),
                start[1] + (end[1] - start[1]) * index / (count - 1),
                100.0, index * 50.0, None, None, None, None) for index in range(count)]
    year_store.replace_samples(conn, activity_id, None, samples)
