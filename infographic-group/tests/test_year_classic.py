import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import year
import year_classic
import year_import
import year_store
from tests import year_fixtures
from year_privacy import Privacy, destination, haversine_m


@pytest.fixture
def conn(tmp_path):
    connection = year_store.connect(tmp_path / "store.db")
    year_import.import_export(year_fixtures.write_export(tmp_path), connection, workers=1)
    return connection


def test_points_frame_hides_home(conn):
    tz = year_store.resolve_timezone("Europe/Istanbul")
    rides = [a for a in year_store.activities_in_year(conn, 2026, tz) if not year_store.is_virtual(a)]
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    frame = year_classic.points_frame(conn, rides, privacy)
    assert set(frame["name"]) == {"101", "102", "106"}
    assert not frame["lat"].isna().any()  # out-and-back rides leave one visible run each
    assert min(haversine_m(*year_fixtures.HOME, lat, lon)
               for lat, lon in zip(frame["lat"], frame["lon"])) > 1000
    whole = year_classic.points_frame(conn, rides, Privacy(home=None))
    assert len(whole) > len(frame)


def test_points_frame_breaks_the_line_across_home(tmp_path):
    conn = year_store.connect(tmp_path / "through.db")
    west = destination(*year_fixtures.HOME, 270, 5000)
    east = destination(*year_fixtures.HOME, 90, 5000)
    year_fixtures.add_straight_ride(conn, 1, west, east)
    rows = conn.execute("SELECT * FROM activities").fetchall()
    frame = year_classic.points_frame(conn, rows, Privacy(home=year_fixtures.HOME, radius_m=1000))
    (gap,) = frame.index[frame["lat"].isna()]
    assert frame["time"].isna()[gap] and frame["dist"].isna()[gap]
    assert frame["lon"][gap - 1] < year_fixtures.HOME[1] < frame["lon"][gap + 1]
    assert set(frame["name"]) == {"1"}


def test_activities_frame_dates_follow_time_zone(conn):
    tz = year_store.resolve_timezone("Europe/Istanbul")
    rows = [conn.execute("SELECT * FROM activities WHERE id = 106").fetchone()]
    assert year_classic.activities_frame(rows, tz)["Activity Date"][0] == "Jan 01, 2026, 01:30:00 AM"
    assert year_classic.activities_frame(rows, None)["Activity Date"][0] == "Dec 31, 2025, 10:30:00 PM"


def test_classic_command_writes_every_plot(conn, tmp_path):
    out = tmp_path / "plots"
    db_path = tmp_path / "store.db"
    figures = plt.get_fignums()
    assert year.main(["--db", str(db_path), "classic", "--year", "2026", "--out", str(out),
                      "--timezone", "Europe/Istanbul"]) == 0
    written = sorted(path.name for path in out.iterdir())
    assert written == sorted(f"2026-{plot}.png" for plot in year_classic.PLOTS)
    assert all((out / name).stat().st_size > 1000 for name in written)
    assert plt.get_fignums() == figures


def test_unknown_plot_is_rejected(conn, tmp_path):
    with pytest.raises(ValueError):
        year_classic.render_classic(conn, 2026, tmp_path, year_store.resolve_timezone("UTC"),
                                    Privacy(home=None), plots=["poster"])


def test_track_plots_need_a_place_to_hide(conn, tmp_path):
    utc = year_store.resolve_timezone("UTC")
    with pytest.raises(ValueError, match="--home"):
        year_classic.render_classic(conn, 2026, tmp_path, utc, Privacy(home=None), plots=["map"])
    unmasked = Privacy(home=None, radius_m=0)
    written = year_classic.render_classic(conn, 2026, tmp_path, utc, unmasked, plots=["facets"])
    assert [path.name for path in written] == ["2026-facets.png"]


def test_classic_command_reports_an_empty_year(conn, tmp_path, capsys):
    assert year.main(["--db", str(tmp_path / "store.db"), "classic", "--year", "2019",
                      "--out", str(tmp_path / "none"), "--plots", "calendar"]) == 1
    assert "No activities in 2019" in capsys.readouterr().err
