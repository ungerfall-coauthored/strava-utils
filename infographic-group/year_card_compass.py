"""Compass and Range: which way and how far your rides take you from home."""

from __future__ import annotations

import datetime as dt
import sqlite3
import statistics
from dataclasses import dataclass

import numpy as np

import year_cards
import year_metrics
import year_store
from year_privacy import Privacy, haversine_m

RANGES_KM = (10, 25, 50, 100)


@dataclass
class Reach:
    distance_m: float
    bearing: float
    day: dt.date


@dataclass
class Compass:
    reaches: list[Reach]

    def sector_counts(self) -> list[int]:
        counts = [0] * 16
        for reach in self.reaches:
            counts[round(reach.bearing / 22.5) % 16] += 1
        return counts

    def range_shares(self) -> list[tuple[str, float]]:
        labels = [f"≤{RANGES_KM[0]} km"] + [f"{a}–{b} km" for a, b in zip(RANGES_KM, RANGES_KM[1:])]
        labels.append(f">{RANGES_KM[-1]} km")
        counts = [0] * len(labels)
        for reach in self.reaches:
            km = reach.distance_m / 1000
            counts[next((i for i, limit in enumerate(RANGES_KM) if km <= limit), len(RANGES_KM))] += 1
        total = len(self.reaches) or 1
        return [(label, count / total) for label, count in zip(labels, counts)]

    def farthest(self) -> Reach | None:
        return max(self.reaches, key=lambda r: r.distance_m, default=None)


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy) -> Compass | None:
    rides = year_metrics.year_rides(conn, year, tz, outdoor=True)
    center = year_metrics.reference_point(conn, rides, privacy.home)
    if center is None:
        return None
    reaches = []
    for activity in rides:
        track = year_store.track(conn, activity["id"])
        if not track:
            continue
        far = max(track, key=lambda point: haversine_m(*center, *point))
        reaches.append(Reach(
            distance_m=haversine_m(*center, *far),
            bearing=year_metrics.bearing_deg(*center, *far),
            day=year_store.local_start(activity, tz).date(),
        ))
    return Compass(reaches=reaches)


def render(result: Compass, year: int):
    import matplotlib.pyplot as plt

    orange = year_cards.hex_color(year_cards.ORANGE)
    counts = result.sector_counts()
    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 11.4), dpi=100)
        grid = fig.add_gridspec(2, 1, height_ratios=[4.2, 1], hspace=0.12,
                                top=0.95, bottom=0.04, left=0.05, right=0.95)
        ax = fig.add_subplot(grid[0], projection="polar")
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)
        angles = np.radians(np.arange(16) * 22.5)
        peak = max(counts) or 1
        ax.bar(angles, counts, width=np.radians(20), bottom=0,
               color=[orange if c == peak else "#b5401a" for c in counts], alpha=0.95)
        ax.set_xticks(angles, year_metrics.COMPASS, fontsize=12)
        ax.set_yticks([])
        ax.spines["polar"].set_color(year_cards.hex_color(year_cards.GRID))
        ax.grid(color=year_cards.hex_color(year_cards.GRID))

        ranges = fig.add_subplot(grid[1])
        left = 0.0
        palette = ["#fdd0a2", "#fdae6b", "#fd8d3c", "#fc4c02", "#d7301f"]
        for (label, share), color in zip(result.range_shares(), palette):
            ranges.barh(0, share, left=left, color=color, height=0.5)
            if share >= 0.12:
                ranges.text(left + share / 2, 0, f"{label}\n{share:.0%}", ha="center", va="center",
                            fontsize=12, color="#111122")
            left += share
        ranges.set_xlim(0, 1)
        ranges.axis("off")
        ranges.set_title("Farthest point from home, share of rides", fontsize=13, loc="left",
                         color=year_cards.hex_color(year_cards.GREY))
    body = year_cards.figure_to_image(fig)

    farthest = result.farthest()
    median_km = statistics.median(r.distance_m for r in result.reaches) / 1000
    within = sum(r.distance_m <= 25_000 for r in result.reaches) / len(result.reaches)
    stats = [
        year_cards.Stat(f"{farthest.distance_m / 1000:,.0f} km {year_metrics.compass_label(farthest.bearing)}",
                        f"farthest from home, {farthest.day:%b} {farthest.day.day}"),
        year_cards.Stat(f"{median_km:,.0f} km", "typical reach (median)"),
        year_cards.Stat(f"{within:.0%}", "of rides stay within 25 km"),
    ]
    return year_cards.render_card(
        "Compass and Range", year,
        subtitle="Which way each ride went: direction of its farthest point from home.",
        body=body, stats=stats, attribution="Data: your Strava export. Directions only; no locations shown.",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz, privacy)
    return render(result, year) if result and result.reaches else None
