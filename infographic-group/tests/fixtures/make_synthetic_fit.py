"""Regenerate synthetic_ride.fit (activity 103 in tests/year_fixtures.py).

Requires the fit-tool package, which the tests themselves do not need:
    python -m pip install fit-tool
    python tests/fixtures/make_synthetic_fit.py
"""

import sys
from pathlib import Path

from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage
from fit_tool.profile.profile_type import FileType, Manufacturer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from year_fixtures import FIT_FIXTURE, track_for  # noqa: E402


def main() -> None:
    points = track_for(103)
    builder = FitFileBuilder(auto_define=True, min_string_size=50)
    file_id = FileIdMessage()
    file_id.type = FileType.ACTIVITY
    file_id.manufacturer = Manufacturer.DEVELOPMENT.value
    file_id.product = 0
    file_id.time_created = round(points[0]["time"].timestamp() * 1000)
    file_id.serial_number = 0x12345678
    builder.add(file_id)
    records = []
    for point in points:
        record = RecordMessage()
        record.timestamp = round(point["time"].timestamp() * 1000)
        record.position_lat = point["lat"]
        record.position_long = point["lon"]
        record.altitude = point["ele"]
        record.distance = point["dist"]
        record.heart_rate = round(point["hr"])
        record.power = round(point["power"])
        record.cadence = round(point["cadence"])
        record.temperature = round(point["temp"])
        records.append(record)
    builder.add_all(records)
    builder.build().to_file(str(FIT_FIXTURE))
    print(f"Wrote {FIT_FIXTURE} ({len(records)} records)")


if __name__ == "__main__":
    main()
