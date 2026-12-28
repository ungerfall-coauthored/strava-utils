import datetime as dt
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

import year
import year_card_climbs as climbs
import year_card_compass as compass
import year_card_daylight as daylight
import year_card_form as form
import year_card_garage as garage
import year_card_new_roads as new_roads
import year_card_rhythm as rhythm
import year_import
import year_metrics
import year_render
import year_store
from tests import year_fixtures
from year_privacy import Privacy, haversine_m

TZ = year_store.resolve_timezone("Europe/Istanbul")
PRIVACY = Privacy(home=year_fixtures.HOME, radius_m=1000)
UNRESOLVED = Privacy(home=None, radius_m=1000)


@pytest.fixture
def conn(tmp_path):
    connection = year_store.connect(tmp_path / "store.db")
    year_import.import_export(year_fixtures.write_export(tmp_path), connection, workers=1)
    return connection


def _store(*rides):
    """In-memory store with (id, UTC start, seconds, type, position or None) rides."""
    connection = year_store.connect(":memory:")
    for activity_id, start, seconds, kind, position in rides:
        year_store.upsert_activity(connection, {
            "id": activity_id, "start_utc": start, "type": kind, "sport_type": kind.replace(" ", ""),
            "elapsed_s": seconds, "moving_s": seconds,
        })
        if position:
            year_store.replace_samples(connection, activity_id, None,
                                       [(0.0, *position, None, 0.0, None, None, None, None)])
    return connection


# ── New Roads Atlas ───────────────────────────────────────────────────────────

def test_new_roads_counts_only_first_visits(conn):
    result = new_roads.compute(conn, 2026, TZ)
    # 2026 rides: 106 south 5 km, 101 east 10 km (first 6 km ridden in 2025), 102 north 12 km.
    assert result.total_m == pytest.approx(54_000, rel=0.02)
    assert result.new_m == pytest.approx(21_000, rel=0.05)
    assert result.new_by_month[0] == pytest.approx(5_000, rel=0.06)   # Jan 1 local time
    assert result.new_by_month[2] == pytest.approx(4_000, rel=0.1)    # beyond last year's 6 km
    assert result.new_by_month[6] == pytest.approx(12_000, rel=0.05)
    assert {s[4] for s in result.segments} >= {-1, 0, 2, 6}


def test_new_roads_without_rides_is_skipped(conn):
    assert new_roads.compute(conn, 2024, TZ) is None
    assert new_roads.build(conn, 2024, TZ, PRIVACY) is None


def test_new_roads_never_draws_inside_or_across_hidden_areas(conn, monkeypatch):
    result = new_roads.compute(conn, 2026, TZ)
    jump = (44.99, 6.99, 45.01, 7.01, 0)  # a GPS gap whose straight line crosses home
    result.segments.append(jump)
    drawn = []
    original = year_metrics.project

    def spy(lat, lon, lat0):
        drawn.append((lat, lon))
        return original(lat, lon, lat0)

    monkeypatch.setattr(year_metrics, "project", spy)
    new_roads.render(result, 2026, PRIVACY)
    assert drawn
    assert not any(PRIVACY.hidden(lat, lon) for lat, lon in drawn)
    assert (44.99, 6.99) not in drawn


def test_new_roads_requires_a_place_to_hide(conn):
    with pytest.raises(ValueError):
        new_roads.build(conn, 2026, TZ, UNRESOLVED)


def test_new_roads_polylines_break_where_a_segment_is_hidden():
    a, b, c, d, e, f = [(44.98, 6.98), (44.99, 6.99), (45.01, 7.01), (45.02, 7.02),
                        (45.03, 7.03), (45.04, 7.04)]
    segments = [(*a, *b, 0), (*b, *c, 0), (*c, *d, 0), (*d, *e, 0), (*e, *f, 1)]  # b–c crosses home
    assert new_roads.visible_runs(segments, PRIVACY) == [(0, [a, b]), (0, [c, d, e]), (1, [e, f])]


def test_new_roads_grid_marks_the_same_cells_with_numpy():
    grid = new_roads._Grid(45.0)
    track = [(45.0, 7.0), (45.0001, 7.0001), (45.003, 7.002), (45.05, 7.05), (45.0502, 7.0503)]
    expected = set()
    for start, end in zip(track, track[1:]):
        length = haversine_m(*start, *end)
        if length <= new_roads.MAX_JUMP_M:  # the 6 km jump is skipped
            expected |= grid.cells_along(start, end, length)
    assert grid.track_cells(track) == expected
    assert grid.track_cells(track[:1]) == set()


# ── Climb Skyline ─────────────────────────────────────────────────────────────

def _profile(*legs, step=10.0):
    """Rows (t, lat, lon, ele, dist) from (meters, grade %) legs, 1 m/s."""
    rows, dist, ele = [], 0.0, 100.0
    for meters, grade in legs:
        for _ in range(int(meters / step)):
            rows.append((dist, 45.0 + dist / 111_320, 7.0, ele, dist))
            dist += step
            ele += step * grade / 100
    rows.append((dist, 45.0 + dist / 111_320, 7.0, ele, dist))
    return rows


def test_detects_a_steady_climb_and_trims_the_flat_approach():
    (climb,) = climbs.detect(_profile((1000, 0), (2000, 6), (1000, -6)))
    assert climb.length_m == pytest.approx(2000, abs=120)
    assert climb.gain_m == pytest.approx(120, abs=10)
    assert climb.category == "Cat 4"


def test_small_dips_keep_one_climb_and_gentle_slopes_are_ignored():
    assert len(climbs.detect(_profile((1000, 5), (100, -4), (1000, 5), (500, -6)))) == 1
    assert climbs.detect(_profile((3000, 2), (1000, -2))) == []


def test_climb_starts_after_rolling_terrain_below_its_base():
    # Bumps of 6 m whose dips end below the first one, then 2 km at 6%.
    (climb,) = climbs.detect(_profile((300, 2), (200, -4), (200, 3), (200, -4), (2000, 6), (500, -6)))
    assert climb.length_m == pytest.approx(2000, abs=120)
    assert climb.grade_pct == pytest.approx(6.0, abs=0.4)


def test_repeated_climbs_merge_and_keep_the_fastest():
    first = climbs.detect(_profile((2000, 6)))[0]
    second = climbs.detect(_profile((2000, 6)))[0]
    second.duration_s = first.duration_s - 60
    (merged,) = climbs.merge_repeats([first, second])
    assert merged.count == 2
    assert merged.duration_s == first.duration_s - 60


def test_long_climbs_merge_when_their_ends_move_along_gentle_slopes():
    def climb(start_lat, end_lat, length_m):
        return climbs.Climb(length_m=length_m, gain_m=0.05 * length_m, duration_s=length_m / 3,
                            start=(start_lat, 7.0), end=(end_lat, 7.0), profile=[])

    # Starts 600 m and summits 300 m apart: one 10 km climb, but two different 2 km climbs.
    pairs = {length: [climb(45.0, 45.1, length), climb(45.0054, 45.1027, length)]
             for length in (10_000, 2_000)}
    assert [c.count for c in climbs.merge_repeats(pairs[10_000])] == [2]
    assert [c.count for c in climbs.merge_repeats(pairs[2_000])] == [1, 1]


def test_skyline_from_rides(conn):
    result = climbs.compute(conn, 2026, TZ)
    hardest = result.climbs[0]
    assert hardest.length_m == pytest.approx(10_000, rel=0.06)
    assert hardest.grade_pct == pytest.approx(4.0, abs=0.3)
    assert hardest.category == "Cat 2"
    assert sum(result.gradient_seconds.values()) > 0


# ── Ride Rhythm Clock ─────────────────────────────────────────────────────────

def test_rhythm_spreads_riding_time_over_local_hours(conn):
    result = rhythm.compute(conn, 2026, TZ)
    assert result.hours.sum() == pytest.approx(2.72, abs=0.01)
    assert result.hours[3, 1] == pytest.approx(0.4, abs=0.01)    # Thu Jan 1, 01:30
    assert result.hours[6, 8] == pytest.approx(0.5, abs=0.01)    # Sun Jul 5, 08:30 for 58 min
    assert result.hours[6, 9] == pytest.approx(0.46, abs=0.01)
    assert result.favorite == (5, 10)
    assert result.persona == "Saturday morning rider"
    assert result.weekend_share == pytest.approx(2.08 / 2.72, abs=0.01)
    assert result.earliest_start == dt.time(8, 30)


def test_rhythm_and_daylight_follow_daylight_saving_changes():
    berlin = year_store.resolve_timezone("Europe/Berlin")
    # Sunday 01:30 CET for 2 h; clocks jump from 02:00 to 03:00, so it ends at 04:30 CEST.
    store = _store((1, "2026-03-29T00:30:00Z", 7200.0, "Ride", None))
    hours = rhythm.compute(store, 2026, berlin).hours
    assert (hours[6, 1], hours[6, 2], hours[6, 3], hours[6, 4]) == pytest.approx((0.5, 0, 1, 0.5))
    result = daylight.compute(store, 2026, berlin, Privacy(home=(52.0, 13.0), radius_m=1000))
    assert result.dark_hours == pytest.approx(2.0)  # before sunrise all the way


# ── Daylight and Temperature ─────────────────────────────────────────────────

def test_sun_times_give_solstice_day_lengths():
    def hours(day, lat):
        sunrise, sunset = year_metrics.sun_times_utc(day, lat, 7.0)
        return (sunset - sunrise).total_seconds() / 3600

    assert 15.2 < hours(dt.date(2026, 6, 21), 45.0) < 15.7
    assert 8.6 < hours(dt.date(2026, 12, 21), 45.0) < 9.2
    assert year_metrics.sun_times_utc(dt.date(2026, 6, 21), 80.0, 7.0) is None


def test_daylight_counts_time_in_the_dark(conn):
    result = daylight.compute(conn, 2026, TZ, PRIVACY)
    # Only the 01:30 New Year ride (24 min) and the 21:00 virtual ride (19.2 min) are dark.
    assert result.dark_hours == pytest.approx((1440 + 1152) / 3600, abs=0.01)
    assert len(result.sun) == 365
    assert result.extreme(coldest=True).temperature == 12


def test_daylight_in_polar_night_and_polar_day():
    oslo = year_store.resolve_timezone("Europe/Oslo")
    store = _store((1, "2026-12-15T10:00:00Z", 3600.0, "Ride", None),
                   (2, "2026-06-21T22:00:00Z", 3600.0, "Ride", None))
    result = daylight.compute(store, 2026, oslo, Privacy(home=(70.0, 19.0), radius_m=1000))
    assert [ride.dark_seconds for ride in result.rides] == [0.0, 3600.0]  # midnight sun, then Dec
    assert result.sun[dt.date(2026, 6, 21)] == (0.0, 24.0)
    assert dt.date(2026, 12, 15) not in result.sun
    # Sunset after midnight near the polar day must not wrap to the top of the chart.
    assert all(sunrise <= sunset for sunrise, sunset in result.sun.values())


def test_virtual_rides_give_no_place_for_the_sun_or_the_map():
    store = _store((1, "2026-02-01T18:00:00Z", 3600.0, "Virtual Ride", year_fixtures.VIRTUAL_ORIGIN))
    rides = year_metrics.year_rides(store, 2026, TZ)
    assert year_metrics.reference_point(store, rides, None) is None
    assert daylight.compute(store, 2026, TZ, UNRESOLVED).dark_hours is None
    assert new_roads.build(store, 2026, TZ, UNRESOLVED) is None  # nothing to hide or draw


# ── Form Waves ────────────────────────────────────────────────────────────────

def test_trimp_and_normalized_power():
    easy = form.trimp([(t, 120.0) for t in range(0, 3601, 5)], max_hr=190, rest_hr=60)
    hard = form.trimp([(t, 170.0) for t in range(0, 3601, 5)], max_hr=190, rest_hr=60)
    assert hard > 2 * easy > 0
    assert form.normalized_power([(t, 200.0) for t in range(600)]) == pytest.approx(200.0)
    assert form.best_20min_power([(t, 250.0 if 100 <= t < 1300 else 100.0) for t in range(2000)]
                                 ) == pytest.approx(250.0)


def test_form_covers_the_year_with_heart_rate_load(conn):
    result = form.compute(conn, 2026, TZ, max_hr=180)
    assert len(result.days) == 365
    assert result.method == "Relative Effort, heart rate"  # the gym session has no file
    assert result.load[result.days.index(dt.date(2026, 3, 14))] > 0
    peak_day, peak = result.peak_fitness()
    assert peak_day.year == 2026 and peak > 0
    assert sum(result.zone_seconds.values()) > 0
    assert result.breaks[0] == (dt.date(2026, 1, 2), dt.date(2026, 1, 9))


def test_max_hr_estimate_stays_within_the_data(conn):
    maxima = [170, 172, 175, 180, 181, 183, 185, 186, 188, 220]
    assert 188 < form.estimate_max_hr(maxima) <= 220
    with pytest.raises(ValueError):
        form.compute(conn, 2026, TZ, max_hr=55)  # below the default resting heart rate


# ── Compass and Range ─────────────────────────────────────────────────────────

def test_compass_finds_direction_and_reach(conn):
    result = compass.compute(conn, 2026, TZ, PRIVACY)
    bearings = sorted(round(r.bearing) % 360 for r in result.reaches)
    assert bearings == [0, 90, 180]
    farthest = result.farthest()
    assert farthest.distance_m == pytest.approx(12_000, rel=0.02)
    assert year_metrics.compass_label(farthest.bearing) == "N"
    shares = dict(result.range_shares())
    assert shares["≤10 km"] >= 1 / 3          # the 5 km ride; the 10 km ride sits on the edge
    assert shares["≤10 km"] + shares["10–25 km"] == pytest.approx(1.0)


# ── Garage Odometer ───────────────────────────────────────────────────────────

def test_garage_totals_per_bike_including_trainer_rides(conn):
    (bike,) = garage.compute(conn, 2026, TZ).bikes  # the trail bike was only ridden in 2025
    assert bike.name == "Road Bike"
    assert bike.distance_m == pytest.approx(68_000)
    assert bike.rides == 5
    assert bike.busiest_month == "Jul"


# ── Rendering ────────────────────────────────────────────────────────────────

def test_cards_command_writes_every_card(conn, tmp_path):
    out = tmp_path / "cards"
    assert year.main(["--db", str(tmp_path / "store.db"), "cards", "--year", "2026",
                      "--out", str(out), "--timezone", "Europe/Istanbul"]) == 0
    names = sorted(path.name for path in out.iterdir())
    assert names == sorted(f"2026-{card}.png" for card in year_render.CARDS)
    for name in names:
        with Image.open(out / name) as image:
            assert image.size == (1080, 1920)


def test_render_cards_reports_cards_without_data(conn, tmp_path):
    written, skipped = year_render.render_cards(conn, 2024, TZ, PRIVACY, tmp_path)
    assert written == []
    assert skipped == list(year_render.CARDS)
    with pytest.raises(ValueError):
        year_render.render_cards(conn, 2026, TZ, PRIVACY, tmp_path, names=["poster"])


def test_cards_command_fails_without_data_or_with_bad_options(conn, tmp_path):
    command = ["--db", str(tmp_path / "store.db"), "cards", "--out", str(tmp_path / "cards")]
    assert year.main(command + ["--year", "2024"]) == 1
    with pytest.raises(SystemExit):
        year.main(command + ["--chain-km", "0"])
