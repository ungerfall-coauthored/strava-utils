import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import year
import year_classic
import year_import
import year_store
from tests import year_fixtures
from year_privacy import Privacy, haversine_m


@pytest.fixture
def conn(tmp_path):
    connection = year_store.connect(tmp_path / "store.db")
    year_import.import_export(year_fixtures.write_export(tmp_path), connection, workers=1)
    return connection


def test_points_frame_hides_home_and_splits_runs(conn):
    tz = year_store.resolve_timezone("Europe/Istanbul")
    rides = [a for a in year_store.activities_in_year(conn, 2026, tz) if not year_store.is_virtual(a)]
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    frame = year_classic.points_frame(conn, rides, privacy, split_hidden=True)
    assert set(frame["name"]) == {"101-0", "102-0", "106-0"}
    assert min(haversine_m(*year_fixtures.HOME, lat, lon)
               for lat, lon in zip(frame["lat"], frame["lon"])) > 1000
    whole = year_classic.points_frame(conn, rides, Privacy(home=None), split_hidden=False)
    assert set(whole["name"]) == {"101", "102", "106"}


def test_activities_frame_dates_follow_time_zone(conn):
    tz = year_store.resolve_timezone("Europe/Istanbul")
    rows = [conn.execute("SELECT * FROM activities WHERE id = 106").fetchone()]
    assert year_classic.activities_frame(rows, tz)["Activity Date"][0] == "Jan 01, 2026, 01:30:00 AM"
    assert year_classic.activities_frame(rows, None)["Activity Date"][0] == "Dec 31, 2025, 10:30:00 PM"


def test_classic_command_writes_every_plot(conn, tmp_path):
    out = tmp_path / "plots"
    db_path = tmp_path / "store.db"
    assert year.main(["--db", str(db_path), "classic", "--year", "2026", "--out", str(out),
                      "--timezone", "Europe/Istanbul"]) == 0
    written = sorted(path.name for path in out.iterdir())
    assert written == sorted(f"2026-{plot}.png" for plot in year_classic.PLOTS)
    assert all((out / name).stat().st_size > 1000 for name in written)


def test_unknown_plot_is_rejected(conn, tmp_path):
    with pytest.raises(ValueError):
        year_classic.render_classic(conn, 2026, tmp_path, year_store.resolve_timezone("UTC"),
                                    Privacy(home=None), plots=["poster"])
