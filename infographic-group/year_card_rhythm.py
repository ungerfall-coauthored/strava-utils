"""Ride Rhythm Clock: when you ride, by weekday and hour of day."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

import numpy as np

import year_cards
import year_metrics
import year_store
from year_privacy import Privacy

PARTS_OF_DAY = ((4, "dawn"), (7, "morning"), (11, "midday"), (14, "afternoon"),
                (18, "evening"), (22, "night"))
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def part_of_day(hour: int) -> str:
    name = "night"
    for start, label in PARTS_OF_DAY:
        if hour >= start:
            name = label
    return name


@dataclass
class Rhythm:
    hours: np.ndarray            # [weekday, hour] → hours ridden
    starts: list[dt.datetime]    # local start times

    @property
    def favorite(self) -> tuple[int, int]:
        weekday, hour = np.unravel_index(int(np.argmax(self.hours)), self.hours.shape)
        return int(weekday), int(hour)

    @property
    def persona(self) -> str:
        weekday, hour = self.favorite
        return f"{WEEKDAY_NAMES[weekday]} {part_of_day(hour)} rider"

    @property
    def weekend_share(self) -> float:
        total = self.hours.sum()
        return float(self.hours[5:].sum() / total) if total else 0.0

    @property
    def earliest_start(self) -> dt.time | None:
        # Rides that start after midnight but before 03:00 are late nights, not early starts.
        times = [s.time() for s in self.starts if s.hour >= 3]
        return min(times) if times else None


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo) -> Rhythm:
    hours = np.zeros((7, 24))
    starts = []
    for activity in year_metrics.year_rides(conn, year, tz):
        moment = year_store.start_utc(activity)
        starts.append(moment.astimezone(tz))
        remaining = activity["elapsed_s"] or activity["moving_s"] or 0.0
        # Step in UTC to each local hour boundary, so daylight-saving changes are exact.
        while remaining > 0:
            local = moment.astimezone(tz)
            chunk = min(remaining, 3600 - (local.minute * 60 + local.second
                                           + local.microsecond / 1e6))
            hours[local.weekday(), local.hour] += chunk / 3600
            remaining -= chunk
            moment += dt.timedelta(seconds=chunk)
    return Rhythm(hours=hours, starts=starts)


def render(result: Rhythm, year: int):
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    colormap = LinearSegmentedColormap.from_list(
        "rhythm", [year_cards.hex_color(year_cards.PANEL), "#7a2a10",
                   year_cards.hex_color(year_cards.ORANGE), "#ffd2a0"])
    theta = np.linspace(0, 2 * np.pi, 25)
    radius = np.arange(3, 11)
    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 10.4), dpi=100)
        ax = fig.add_subplot(projection="polar")
        fig.subplots_adjust(top=0.94, bottom=0.06, left=0.06, right=0.94)
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)
        ax.pcolormesh(theta, radius, result.hours, cmap=colormap, shading="flat",
                      edgecolors=year_cards.hex_color(year_cards.BG), linewidth=1.2)
        ax.set_xticks(np.linspace(0, 2 * np.pi, 8, endpoint=False),
                      [f"{h:02d}:00" for h in range(0, 24, 3)], fontsize=13)
        ax.set_yticks([])
        ax.set_ylim(0, 10.2)
        ax.grid(False)
        ax.spines["polar"].set_visible(False)
        for index, name in enumerate(year_metrics.WEEKDAYS):
            ax.text(np.radians(-6), 3.5 + index, name, fontsize=10, ha="center", va="center",
                    color=year_cards.hex_color(year_cards.GREY))
        ax.text(0, 0, result.persona.replace(" ", "\n", 1), ha="center", va="center",
                fontsize=14, fontweight="bold", color=year_cards.hex_color(year_cards.WHITE))
    body = year_cards.figure_to_image(fig)

    weekday, hour = result.favorite
    earliest = result.earliest_start
    stats = [
        year_cards.Stat(f"{year_metrics.WEEKDAYS[weekday]} {hour:02d}:00", "your busiest hour"),
        year_cards.Stat(f"{result.weekend_share:.0%}", "of riding time on weekends"),
        year_cards.Stat(earliest.strftime("%H:%M") if earliest else "–", "earliest start"),
    ]
    return year_cards.render_card(
        "Ride Rhythm Clock", year,
        subtitle="When you ride: hours of riding by weekday (rings, Monday inside) and time of day.",
        body=body, stats=stats, attribution="Data: your Strava export. Local time.",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz)
    return render(result, year) if result.hours.sum() > 0 else None
