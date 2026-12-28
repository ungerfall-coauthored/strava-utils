import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import year_import
import year_store
from tests import year_fixtures
from year_privacy import Privacy, detect_home, haversine_m, parse_home, resolve_privacy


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


def test_segments_drop_points_near_home():
    privacy = Privacy(home=year_fixtures.HOME, radius_m=1000)
    track = [(p["lat"], p["lon"]) for p in year_fixtures.synthetic_track(
        year_fixtures.ACTIVITIES[101][0], 90, 10, 0)]
    runs = privacy.segments(track)
    assert len(runs) == 1  # out-and-back: the hidden ends leave one visible run
    assert all(haversine_m(*year_fixtures.HOME, lat, lon) > 1000 for lat, lon in runs[0])
    crossing = [(45.0, 6.98), (45.0, 6.99), (45.0, 7.0), (45.0, 7.01), (45.0, 7.02)]
    assert privacy.segments(crossing) == [[(45.0, 6.98)], [(45.0, 7.02)]]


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
    assert resolve_privacy(conn, "10,20", 500) == Privacy(home=(10.0, 20.0), radius_m=500)
    assert not resolve_privacy(conn, None, 0).active
    assert resolve_privacy(conn, None, 800).active
