import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import year_import
import year_store
from tests import year_fixtures
from year_privacy import (OFFSET_SHARE, Privacy, destination, detect_home, detect_places,
                          haversine_m, parse_home, resolve_privacy)


@pytest.fixture
def conn(tmp_path):
    connection = year_store.connect(tmp_path / "store.db")
    year_import.import_export(year_fixtures.write_export(tmp_path), connection, workers=1)
    return connection


def test_detects_home_from_ride_endpoints_and_ignores_virtual_rides(conn):
    home = detect_home(conn)
    assert home is not None
    assert haversine_m(home.lat, home.lon, *year_fixtures.HOME) < 50
    assert home.endpoints == 8  # four outdoor rides, each starting and ending at home


def test_no_home_without_enough_endpoints(tmp_path):
    empty = year_store.connect(tmp_path / "empty.db")
    assert detect_home(empty) is None


def test_commuter_home_and_work_are_both_detected(tmp_path):
    conn = year_store.connect(tmp_path / "commute.db")
    work = destination(*year_fixtures.HOME, 45, 6000)
    for index in range(6):
        trip = (year_fixtures.HOME, work) if index % 2 else (work, year_fixtures.HOME)
        year_fixtures.add_straight_ride(conn, 900 + index, *trip)
    places = detect_places(conn)
    assert len(places) == 2
    assert {place.endpoints for place in places} == {6}
    for spot in (year_fixtures.HOME, work):
        assert min(haversine_m(place.lat, place.lon, *spot) for place in places) < 1
    privacy = resolve_privacy(conn, None, 1000)
    assert privacy.hidden(*year_fixtures.HOME) and privacy.hidden(*work)


def test_segments_drop_points_near_home():
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    track = [(p["lat"], p["lon"]) for p in year_fixtures.synthetic_track(
        year_fixtures.ACTIVITIES[101][0], 90, 10, 0)]
    runs = privacy.segments(track)
    assert len(runs) == 1  # out-and-back: the hidden ends leave one visible run
    assert all(haversine_m(*year_fixtures.HOME, lat, lon) > 1000 for lat, lon in runs[0])
    crossing = [(45.0, 6.98), (45.0, 6.99), (45.0, 7.0), (45.0, 7.01), (45.0, 7.02)]
    assert privacy.segments(crossing) == [[(45.0, 6.98)], [(45.0, 7.02)]]


def test_hidden_is_exact_at_the_radius():
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    for bearing in range(0, 360, 15):
        assert privacy.hidden(*destination(*year_fixtures.HOME, bearing, 999.5))
        assert not privacy.hidden(*destination(*year_fixtures.HOME, bearing, 1000.5))


def test_segments_split_where_a_gap_would_cross_home():
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    west = destination(*year_fixtures.HOME, 270, 1200)
    east = destination(*year_fixtures.HOME, 90, 1200)
    north = destination(*year_fixtures.HOME, 0, 3000)  # the line passes 1.1 km from home
    assert privacy.segments([west, east]) == [[west], [east]]
    assert privacy.segments([west, north]) == [[west, north]]


def test_inactive_privacy_keeps_everything():
    points = [(45.0, 7.0), (45.0, 7.001)]
    assert Privacy(home=None).segments(points) == [points]
    assert Privacy(home=(45.0, 7.0), radius_m=0).segments(points) == [points]


def test_parse_home_validates_input():
    assert parse_home("45.1,7.2") == (45.1, 7.2)
    for bad in ("45.1", "a,b", "91,0"):
        with pytest.raises(ValueError):
            parse_home(bad)


def test_resolve_privacy_prefers_explicit_home(conn):
    privacy = resolve_privacy(conn, "10,20", 500)
    assert privacy.radius_m == 500 * (1 + OFFSET_SHARE)
    assert not privacy.others
    for bearing in range(0, 360, 10):
        assert privacy.hidden(*destination(10.0, 20.0, bearing, 499))
    assert not resolve_privacy(conn, None, 0).active
    assert resolve_privacy(conn, None, 800).active
    assert len(resolve_privacy(conn, ["10,20", "11,21"], 500).centers) == 2


def test_hidden_disc_is_not_centered_on_home_but_stays_put(conn, tmp_path):
    privacy = resolve_privacy(conn, None, 1000)
    shift = haversine_m(*privacy.home, *year_fixtures.HOME)
    assert 0 < shift <= OFFSET_SHARE * 1000 + 1
    assert resolve_privacy(conn, None, 1000) == privacy
    other = year_store.connect(tmp_path / "other.db")
    year_import.import_export(year_fixtures.write_export(tmp_path / "again"), other, workers=1)
    assert resolve_privacy(other, None, 1000).home != privacy.home
