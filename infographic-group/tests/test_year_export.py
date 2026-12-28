import datetime as dt
import gzip
import sys
from pathlib import Path

import fitdecode
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import year_export
from tests import year_fixtures

UTC = dt.timezone.utc


def _rows_by_id():
    return {row["id"]: row for row in year_export.read_activities_csv(year_fixtures.activities_csv())}


def test_csv_uses_precise_copy_of_repeated_columns():
    rows = _rows_by_id()
    ride = rows[102]
    assert ride["distance_m"] == pytest.approx(24_000.0)
    assert ride["elapsed_s"] == pytest.approx(24_000 / 25_000 * 3600)
    assert ride["commute"] == 1  # only the second "Commute" column is true
    assert ride["media_count"] == 2
    assert ride["sport_type"] == "Ride"
    assert rows[101]["newly_explored_m"] == pytest.approx(1500.0)


def test_csv_treats_missing_heart_rate_and_power_as_unknown():
    gym = _rows_by_id()[104]
    assert gym["avg_hr"] is None
    assert gym["avg_watts"] is None
    assert gym["filename"] is None


def test_csv_single_distance_column_is_kilometers():
    text = "Activity ID,Activity Date,Activity Type,Distance\n1,\"Jan 2, 2026, 7:05:00 AM\",Ride,12.5\n"
    (row,) = year_export.read_activities_csv(text)
    assert row["distance_m"] == pytest.approx(12_500.0)


def test_activity_date_is_read_as_utc():
    assert year_export.parse_activity_date("Dec 31, 2025, 10:30:00 PM") == dt.datetime(
        2025, 12, 31, 22, 30, tzinfo=UTC)
    with pytest.raises(ValueError):
        year_export.parse_activity_date("31.12.2025 22:30")


def test_gpx_keeps_extensions_including_zero_power():
    parsed = year_export.parse_activity_file(
        "101.gpx", year_fixtures.gpx_bytes(year_fixtures.track_for(101)))
    assert parsed.start_utc == dt.datetime(2026, 3, 14, 7, 0, tzinfo=UTC)
    t, lat, lon, ele, dist, hr, power, cadence, temp = parsed.samples[1]
    assert (hr, cadence, temp) == (120.0, 85.0, 12.0)
    assert any(sample[6] == 0.0 for sample in parsed.samples)
    assert parsed.samples[-1][4] == pytest.approx(20_000.0, rel=0.01)  # distance from positions


def test_gzipped_tcx_with_leading_whitespace():
    data = gzip.compress(year_fixtures.tcx_bytes(year_fixtures.track_for(102)))
    parsed = year_export.parse_activity_file("102.tcx.gz", data)
    assert parsed.start_utc == dt.datetime(2026, 7, 5, 5, 30, tzinfo=UTC)
    middle = parsed.samples[len(parsed.samples) // 2]
    assert middle[5] is not None and middle[6] is not None
    assert parsed.samples[-1][4] == pytest.approx(24_000.0, rel=0.01)


def test_fit_fixture_converts_semicircles_to_degrees():
    parsed = year_export.parse_activity_file(
        "103.fit.gz", gzip.compress(year_fixtures.FIT_FIXTURE.read_bytes()))
    assert parsed.start_utc == dt.datetime(2025, 9, 10, 6, 0, tzinfo=UTC)
    lat, lon = parsed.samples[0][1:3]
    assert lat == pytest.approx(year_fixtures.HOME[0], abs=1e-5)
    assert lon == pytest.approx(year_fixtures.HOME[1], abs=1e-5)
    assert max(sample[6] for sample in parsed.samples) == 240


def test_truncated_fit_keeps_the_readable_records():
    data = year_fixtures.FIT_FIXTURE.read_bytes()
    full = year_export.parse_activity_file("a.fit", data)
    partial = year_export.parse_activity_file("a.fit", data[: len(data) // 2])
    assert 0 < len(partial.samples) < len(full.samples)
    assert partial.start_utc == full.start_utc
    with pytest.raises(fitdecode.FitError):
        year_export.parse_activity_file("a.fit", data[:20])


def test_min_interval_thins_samples():
    data = year_fixtures.gpx_bytes(year_fixtures.track_for(101))
    full = year_export.parse_activity_file("a.gpx", data).samples
    thinned = year_export.parse_activity_file("a.gpx", data, min_interval=30).samples
    assert len(thinned) < len(full) / 5
    gaps = [b[0] - a[0] for a, b in zip(thinned, thinned[1:])]
    assert min(gaps) >= 30


def test_unsupported_file_type_is_rejected():
    assert not year_export.is_supported_file("activities/1.kml")
    with pytest.raises(ValueError):
        year_export.parse_activity_file("1.kml", b"")
