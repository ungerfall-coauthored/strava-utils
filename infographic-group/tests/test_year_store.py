import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import year_import
import year_store
from tests import year_fixtures


def _imported(tmp_path, as_zip=False):
    conn = year_store.connect(tmp_path / f"store-{as_zip}.db")
    report = year_import.import_export(year_fixtures.write_export(tmp_path, as_zip), conn,
                                       workers=1)
    return conn, report


def _sample_counts(conn):
    return dict(conn.execute("SELECT id, sample_count FROM activities ORDER BY id").fetchall())


def test_import_reports_files_and_gaps(tmp_path):
    conn, report = _imported(tmp_path)
    assert report.activities == 7
    assert report.with_samples == 5
    assert report.without_file == 1
    assert report.missing_files == [107]
    assert report.errors == {}
    assert year_store.get_meta(conn, "export_path").endswith("export")


def test_zip_and_folder_imports_match(tmp_path):
    folder_conn, _ = _imported(tmp_path)
    zip_conn, report = _imported(tmp_path, as_zip=True)
    assert report.missing_files == [107]
    assert _sample_counts(zip_conn) == _sample_counts(folder_conn)


def test_reimport_replaces_samples(tmp_path):
    conn, _ = _imported(tmp_path)
    before = conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
    year_import.import_export(year_fixtures.write_export(tmp_path), conn, workers=1)
    assert conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0] == before


def test_parallel_import_matches_serial(tmp_path):
    serial, _ = _imported(tmp_path)
    parallel = year_store.connect(tmp_path / "parallel.db")
    year_import.import_export(year_fixtures.write_export(tmp_path), parallel, workers=2)
    assert _sample_counts(parallel) == _sample_counts(serial)


def test_year_filter_uses_local_time(tmp_path):
    conn, _ = _imported(tmp_path)
    istanbul = year_store.resolve_timezone("Europe/Istanbul")
    ids_2026 = [row["id"] for row in year_store.activities_in_year(conn, 2026, istanbul)]
    assert ids_2026 == [106, 105, 104, 101, 107, 102]  # 106 is Jan 1, 01:30 in Istanbul
    utc = year_store.resolve_timezone("UTC")
    assert 106 not in [row["id"] for row in year_store.activities_in_year(conn, 2026, utc)]
    rides = year_store.activities_in_year(conn, 2026, istanbul, types={"Ride"})
    assert {row["id"] for row in rides} == {101, 102, 106, 107}


def test_file_start_time_is_preferred(tmp_path):
    conn, _ = _imported(tmp_path)
    row = conn.execute("SELECT * FROM activities WHERE id = 101").fetchone()
    assert row["file_start_utc"] == "2026-03-14T07:00:00Z"
    assert year_store.start_utc(row).isoformat() == "2026-03-14T07:00:00+00:00"
    assert year_store.track(conn, 101)[0] == (year_fixtures.HOME[0], year_fixtures.HOME[1])


def test_default_db_path_respects_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("STRAVA_UTILS_DB", str(tmp_path / "custom.db"))
    assert year_store.default_db_path() == tmp_path / "custom.db"
    monkeypatch.delenv("STRAVA_UTILS_DB")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert year_store.default_db_path() == tmp_path / "strava-utils" / "strava-export.db"


def test_timezone_resolution_order(monkeypatch):
    monkeypatch.setenv("STRAVA_UTILS_TZ", "Asia/Tokyo")
    assert str(year_store.resolve_timezone()) == "Asia/Tokyo"
    assert str(year_store.resolve_timezone("Europe/Istanbul")) == "Europe/Istanbul"
