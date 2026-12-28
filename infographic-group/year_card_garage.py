"""Garage Odometer: the bikes behind the kilometers."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, field

import year_cards
import year_metrics
import year_store
from year_privacy import Privacy

DEFAULT_CHAIN_KM = 3000.0
DEFAULT_TIRE_KM = 5000.0
MAX_BIKES = 4


@dataclass
class Bike:
    name: str
    distance_m: float = 0.0
    moving_s: float = 0.0
    rides: int = 0
    by_month: list[float] = field(default_factory=lambda: [0.0] * 12)

    @property
    def busiest_month(self) -> str:
        if not any(self.by_month):
            return "–"
        return year_metrics.MONTHS[max(range(12), key=lambda m: self.by_month[m])]


@dataclass
class Garage:
    bikes: list[Bike]  # most distance first

    @property
    def total_m(self) -> float:
        return sum(b.distance_m for b in self.bikes)


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo) -> Garage:
    bikes: dict[str, Bike] = {}
    for activity in year_metrics.year_rides(conn, year, tz):
        if not activity["gear"]:
            continue
        bike = bikes.setdefault(activity["gear"], Bike(name=activity["gear"]))
        distance = activity["distance_m"] or 0.0
        bike.distance_m += distance
        bike.moving_s += activity["moving_s"] or activity["elapsed_s"] or 0.0
        bike.rides += 1
        bike.by_month[year_store.local_start(activity, tz).month - 1] += distance
    return Garage(bikes=sorted(bikes.values(), key=lambda b: b.distance_m, reverse=True))


def render(result: Garage, year: int, chain_km: float = DEFAULT_CHAIN_KM,
           tire_km: float = DEFAULT_TIRE_KM):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Wedge

    shown = result.bikes[:MAX_BIKES]
    orange = year_cards.hex_color(year_cards.ORANGE)
    grey = year_cards.hex_color(year_cards.GREY)
    rows = 2 if len(shown) > 2 else 1
    columns = 1 if len(shown) == 1 else 2
    with year_cards.dark_style():
        fig, axes = plt.subplots(rows, columns, figsize=(9.6, 10.8 if rows == 2 else 6.0), dpi=100,
                                 squeeze=False)
        for ax in axes.flat:
            ax.axis("off")
        for ax, bike in zip(axes.flat, shown):
            share = bike.distance_m / result.total_m if result.total_m else 0.0
            ax.set_xlim(-1.2, 1.2)
            ax.set_ylim(-1.1, 1.25)
            ax.set_aspect("equal")
            ax.add_patch(Wedge((0, 0), 1.0, 0, 180, width=0.22, color="#2c2c52"))
            ax.add_patch(Wedge((0, 0), 1.0, 180 - 180 * share, 180, width=0.22, color=orange))
            ax.text(0, 0.18, year_metrics.fmt_km(bike.distance_m), ha="center", fontsize=24,
                    fontweight="bold")
            ax.text(0, -0.08, f"{share:.0%} of the year", ha="center", fontsize=13, color=grey)
            ax.text(0, -0.42, bike.name[:26], ha="center", fontsize=16, fontweight="bold")
            ax.text(0, -0.68, f"{bike.rides} rides · {year_metrics.fmt_hours(bike.moving_s)} · "
                              f"busiest {bike.busiest_month}", ha="center", fontsize=12, color=grey)
            ax.text(0, -0.92, f"≈{bike.distance_m / 1000 / chain_km:.1f} chains · "
                              f"≈{bike.distance_m / 1000 / tire_km:.1f} tire sets", ha="center",
                    fontsize=12, color=grey)
        fig.subplots_adjust(left=0.02, right=0.98, top=0.98, bottom=0.02, hspace=0.12, wspace=0.05)
    body = year_cards.figure_to_image(fig)

    top = result.bikes[0]
    stats = [
        year_cards.Stat(top.name if len(top.name) <= 12 else top.name[:11] + "…", "bike of the year"),
        year_cards.Stat(str(len(result.bikes)), "bikes ridden"),
        year_cards.Stat(f"≈{result.total_m / 1000 / chain_km:.1f}", "chains worn (estimate)"),
    ]
    return year_cards.render_card(
        "Garage Odometer", year,
        subtitle="Distance per bike this year, with a rough wear estimate.",
        body=body, stats=stats,
        attribution=f"Data: your Strava export. Estimates use {chain_km:,.0f} km per chain "
                    f"and {tire_km:,.0f} km per set of tires.",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz)
    if not result.bikes:
        return None
    return render(result, year, chain_km=getattr(options, "chain_km", DEFAULT_CHAIN_KM),
                  tire_km=getattr(options, "tire_km", DEFAULT_TIRE_KM))
