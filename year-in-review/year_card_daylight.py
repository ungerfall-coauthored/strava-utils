"""Daylight and Temperature: every ride against sunrise, sunset, and temperature."""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
from dataclasses import dataclass, field

import year_cards
import year_metrics
import year_store
from year_privacy import Privacy

TEMP_RANGE = (-5.0, 35.0)
# Polar day: the sun is up from before the ride starts until after it ends.
ALWAYS_UP = (dt.datetime.min.replace(tzinfo=dt.timezone.utc),
             dt.datetime.max.replace(tzinfo=dt.timezone.utc))


@dataclass
class RideBar:
    day: dt.date
    start_hour: float
    end_hour: float
    temperature: float | None
    dark_seconds: float


@dataclass
class Daylight:
    rides: list[RideBar]
    # Local sunrise and sunset hours; polar days are (0, 24) and polar nights are missing.
    sun: dict[dt.date, tuple[float, float]] = field(default_factory=dict)
    located: bool = False  # sun times need a place; without one the time in the dark is unknown

    @property
    def dark_hours(self) -> float | None:
        if not self.located:
            return None
        return sum(r.dark_seconds for r in self.rides) / 3600

    def extreme(self, coldest: bool) -> RideBar | None:
        known = [r for r in self.rides if r.temperature is not None]
        if not known:
            return None
        return (min if coldest else max)(known, key=lambda r: r.temperature)


def _hours(moment: dt.datetime) -> float:
    return moment.hour + moment.minute / 60 + moment.second / 3600


def _clock_hours(moment: dt.datetime, day: dt.date) -> float:
    """Local clock hours from the start of ``day``, within 0–24.

    Near polar days the sun can set after midnight or rise before it; clamping
    keeps the band continuous instead of wrapping to the other end of the day.
    """
    return min(24.0, max(0.0, (moment.date() - day).days * 24 + _hours(moment)))


def _overlap(start: dt.datetime, end: dt.datetime, low: dt.datetime, high: dt.datetime) -> float:
    return max(0.0, (min(end, high) - max(start, low)).total_seconds())


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy) -> Daylight:
    rides = year_metrics.year_rides(conn, year, tz)
    location = year_metrics.reference_point(conn, rides, privacy.home)
    # None means polar night: the sun does not rise that day.
    sun_utc: dict[dt.date, tuple[dt.datetime, dt.datetime] | None] = {}
    result = Daylight(rides=[], located=location is not None)
    if location:
        day = dt.date(year, 1, 1)
        while day.year == year:
            times = year_metrics.sun_times_utc(day, *location)
            if times:
                result.sun[day] = (_clock_hours(times[0].astimezone(tz), day),
                                   _clock_hours(times[1].astimezone(tz), day))
            elif year_metrics.sun_always_up(day, location[0]):
                times = ALWAYS_UP
                result.sun[day] = (0.0, 24.0)
            sun_utc[day] = times
            day += dt.timedelta(days=1)

    for activity in rides:
        # Durations use UTC so that a ride across a daylight-saving change keeps its length.
        start_utc = year_store.start_utc(activity)
        seconds = activity["elapsed_s"] or activity["moving_s"] or 0.0
        end_utc = start_utc + dt.timedelta(seconds=seconds)
        start = start_utc.astimezone(tz)
        dark = 0.0
        if location:
            times = sun_utc[start.date()]
            daylight = _overlap(start_utc, end_utc, *times) if times else 0.0
            dark = seconds - daylight
        temperature = activity["avg_temp"]
        if temperature is None:
            temperature = activity["weather_temp"]
        result.rides.append(RideBar(
            day=start.date(), start_hour=_hours(start),
            end_hour=min(24.0, _hours(start) + seconds / 3600),
            temperature=temperature, dark_seconds=dark,
        ))
    return result


def render(result: Daylight, year: int):
    import matplotlib
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize

    colormap = matplotlib.colormaps["coolwarm"]
    norm = Normalize(*TEMP_RANGE)
    first = dt.date(year, 1, 1)
    days_in_year = (dt.date(year + 1, 1, 1) - first).days
    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 11.4), dpi=100)
        grid = fig.add_gridspec(2, 1, height_ratios=[20, 1], hspace=0.16,
                                top=0.98, bottom=0.06, left=0.12, right=0.97)
        ax = fig.add_subplot(grid[0])
        if result.sun:
            days = [first + dt.timedelta(days=i) for i in range(days_in_year)]
            # NaN leaves a gap in the band and lines during polar nights.
            sunrise = [result.sun[d][0] if d in result.sun else math.nan for d in days]
            sunset = [result.sun[d][1] if d in result.sun else math.nan for d in days]
            x = list(range(days_in_year))
            ax.fill_between(x, sunrise, sunset, color="#2c2c52", linewidth=0)
            ax.plot(x, sunrise, color="#ffd27f", linewidth=1.2)
            ax.plot(x, sunset, color="#ff9f5a", linewidth=1.2)
        for ride in result.rides:
            color = "#9a9ab0" if ride.temperature is None else colormap(norm(ride.temperature))
            ax.vlines((ride.day - first).days, ride.start_hour, ride.end_hour, color=color,
                      linewidth=2.4)
        ax.set_xlim(0, days_in_year)
        ax.set_ylim(24, 0)
        ax.set_yticks(range(0, 25, 3), [f"{h:02d}:00" for h in range(0, 25, 3)])
        month_starts = [(dt.date(year, m, 1) - first).days for m in range(1, 13)]
        ax.set_xticks(month_starts, [m[0] for m in year_metrics.MONTHS])
        ax.tick_params(labelsize=13)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.grid(axis="y", alpha=0.25)

        bar = fig.add_subplot(grid[1])
        colorbar = fig.colorbar(matplotlib.cm.ScalarMappable(norm=norm, cmap=colormap), cax=bar,
                                orientation="horizontal")
        colorbar.set_label("Ride temperature (°C)", color=year_cards.hex_color(year_cards.GREY),
                           fontsize=13)
        colorbar.ax.tick_params(labelsize=12)
        colorbar.outline.set_visible(False)
    body = year_cards.figure_to_image(fig)

    def describe(ride: RideBar | None) -> str:
        return f"{ride.temperature:.0f}°C" if ride else "–"

    coldest, hottest = result.extreme(coldest=True), result.extreme(coldest=False)
    dark = result.dark_hours
    stats = [
        year_cards.Stat(f"{dark:,.0f} h" if dark is not None else "–",
                        "ridden before sunrise or after sunset"),
        year_cards.Stat(describe(coldest), f"coldest ride{f', {coldest.day:%b} {coldest.day.day}' if coldest else ''}"),
        year_cards.Stat(describe(hottest), f"hottest ride{f', {hottest.day:%b} {hottest.day.day}' if hottest else ''}"),
    ]
    sun_note = ("Sun times computed for your area." if result.located
                else "No outdoor GPS track, so sun times are unknown.")
    return year_cards.render_card(
        "Daylight and Temperature", year,
        subtitle="Each ride from start to finish against daylight (shaded), colored by temperature.",
        body=body, stats=stats, attribution=f"Data: your Strava export. {sun_note}",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz, privacy)
    return render(result, year) if result.rides else None
