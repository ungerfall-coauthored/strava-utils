"""Form Waves: fitness, fatigue, and form through the year."""

from __future__ import annotations

import datetime as dt
import math
import sqlite3
import statistics
from dataclasses import dataclass, field

import year_cards
import year_metrics
import year_store
from year_privacy import Privacy

FITNESS_DAYS = 42
FATIGUE_DAYS = 7
WARMUP_DAYS = 92          # start the averages before January so they are not zero
MAX_STEP_S = 30.0
BREAK_DAYS = 7
DEFAULT_REST_HR = 60.0
ZONES = (("Z1", 0.0, 0.6), ("Z2", 0.6, 0.7), ("Z3", 0.7, 0.8), ("Z4", 0.8, 0.9),
         ("Z5", 0.9, math.inf))


@dataclass
class Form:
    days: list[dt.date]
    load: list[float]
    fitness: list[float]
    fatigue: list[float]
    form: list[float]
    zone_seconds: dict[str, float]
    breaks: list[tuple[dt.date, dt.date]] = field(default_factory=list)
    longest_ride: dt.date | None = None
    method: str = ""

    def peak_fitness(self) -> tuple[dt.date, float]:
        index = max(range(len(self.days)), key=lambda i: self.fitness[i])
        return self.days[index], self.fitness[index]

    def best_week(self) -> float:
        return max((sum(self.load[i:i + 7]) for i in range(0, max(1, len(self.load) - 6))), default=0.0)

    def easy_share(self) -> float:
        total = sum(self.zone_seconds.values())
        return (self.zone_seconds["Z1"] + self.zone_seconds["Z2"]) / total if total else 0.0


def trimp(rows: list, max_hr: float, rest_hr: float) -> float:
    """Banister TRIMP from (t, hr) samples."""
    total, previous = 0.0, None
    for t, hr in rows:
        if previous is not None and hr is not None:
            minutes = min(t - previous, MAX_STEP_S) / 60
            reserve = min(max((hr - rest_hr) / (max_hr - rest_hr), 0.0), 1.0)
            total += minutes * reserve * 0.64 * math.exp(1.92 * reserve)
        previous = t
    return total


def normalized_power(rows: list) -> float | None:
    """Normalized power from (t, watts) samples using a 30 s rolling mean."""
    rows = [(t, w) for t, w in rows if w is not None]
    if len(rows) < 30:
        return None
    window, low, total, rolled = 30.0, 0, 0.0, []
    for high, (t, watts) in enumerate(rows):
        total += watts
        while rows[low][0] <= t - window:
            total -= rows[low][1]
            low += 1
        rolled.append(total / (high - low + 1))
    return (sum(v ** 4 for v in rolled) / len(rolled)) ** 0.25


def best_20min_power(rows: list) -> float | None:
    rows = [(t, w) for t, w in rows if w is not None]
    if not rows or rows[-1][0] - rows[0][0] < 1200:
        return None
    best, low, total = 0.0, 0, 0.0
    for high, (t, watts) in enumerate(rows):
        total += watts
        while rows[low][0] <= t - 1200:  # window (t - 20 min, t]
            total -= rows[low][1]
            low += 1
        if t - rows[0][0] >= 1200:
            best = max(best, total / (high - low + 1))
    return best or None


def _rows(conn: sqlite3.Connection, activity_id: int, column: str) -> list[tuple[float, float]]:
    return conn.execute(
        f"SELECT t, {column} FROM samples WHERE activity_id = ? AND {column} IS NOT NULL ORDER BY t",
        (activity_id,),
    ).fetchall()


def estimate_max_hr(maxima: list[float]) -> float:
    """The 99th percentile of per-activity maxima, so one-off spikes are ignored."""
    if len(maxima) < 2:
        return maxima[0] if maxima else 190.0
    # "inclusive" stays within the data; the default method overshoots the top with few values.
    return statistics.quantiles(maxima, n=100, method="inclusive")[98]


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, ftp: float | None = None,
            max_hr: float | None = None, rest_hr: float | None = None) -> Form:
    first, last = dt.date(year, 1, 1), dt.date(year, 12, 31)
    warmup = first - dt.timedelta(days=WARMUP_DAYS)
    activities = [
        a for a in year_store.activities_in_year(conn, year - 1, tz) + year_store.activities_in_year(conn, year, tz)
        if year_store.local_start(a, tz).date() >= warmup
    ]

    # First pass: athlete maxima, so every activity is scored on the same scale.
    if max_hr is None:
        maxima = [a["max_hr"] for a in activities if a["max_hr"]]
        for activity in activities:
            (sample_max,) = conn.execute("SELECT MAX(hr) FROM samples WHERE activity_id = ?",
                                         (activity["id"],)).fetchone()
            if sample_max:
                maxima.append(sample_max)
        max_hr = estimate_max_hr(maxima)
    rest_hr = rest_hr or DEFAULT_REST_HR
    if max_hr <= rest_hr:
        raise ValueError(f"Maximum heart rate ({max_hr:.0f}) must be above the resting heart rate "
                         f"({rest_hr:.0f}); set --max-hr and --rest-hr")
    if ftp is None:
        bests = [best_20min_power(_rows(conn, a["id"], "power")) for a in activities if a["avg_watts"]]
        bests = [b for b in bests if b]
        ftp = 0.95 * max(bests) if bests else None

    # Second pass: one activity at a time to keep memory flat on large exports.
    loads: dict[dt.date, float] = {}
    zone_seconds = {name: 0.0 for name, _, _ in ZONES}
    methods = set()
    for activity in activities:
        day = year_store.local_start(activity, tz).date()
        hr_rows = _rows(conn, activity["id"], "hr")
        seconds = activity["moving_s"] or activity["elapsed_s"] or 0.0
        np_watts = normalized_power(_rows(conn, activity["id"], "power")) if ftp else None
        if len(hr_rows) > 30:
            load, method = trimp(hr_rows, max_hr, rest_hr), "heart rate"
        elif np_watts:
            load, method = seconds / 3600 * (np_watts / ftp) ** 2 * 100, "power"
        elif activity["relative_effort"]:
            load, method = activity["relative_effort"], "Relative Effort"
        else:
            load, method = seconds / 60 * 0.75, "duration"
        loads[day] = loads.get(day, 0.0) + load
        methods.add(method)
        if day.year == year:
            for (t0, _), (t1, hr) in zip(hr_rows, hr_rows[1:]):
                share = hr / max_hr
                zone = next(name for name, low, high in ZONES if low <= share < high)
                zone_seconds[zone] += min(t1 - t0, MAX_STEP_S)

    days, load, fitness, fatigue, form = [], [], [], [], []
    ctl = atl = 0.0
    day = warmup
    while day <= last:
        today = loads.get(day, 0.0)
        if day >= first:
            days.append(day)
            load.append(today)
            form.append(ctl - atl)  # form uses yesterday's fitness and fatigue
        ctl += (today - ctl) / FITNESS_DAYS
        atl += (today - atl) / FATIGUE_DAYS
        if day >= first:
            fitness.append(ctl)
            fatigue.append(atl)
        day += dt.timedelta(days=1)

    breaks, run_start = [], None
    for index, day in enumerate(days + [None]):
        idle = day is not None and load[index] == 0
        if idle and run_start is None:
            run_start = day
        elif not idle and run_start is not None:
            end = days[index - 1]
            if (end - run_start).days + 1 >= BREAK_DAYS:
                breaks.append((run_start, end))
            run_start = None

    in_year = [a for a in activities
               if year_store.local_start(a, tz).year == year and year_metrics.is_ride(a)]
    longest = max(in_year, key=lambda a: a["distance_m"] or 0, default=None)
    return Form(days=days, load=load, fitness=fitness, fatigue=fatigue, form=form,
                zone_seconds=zone_seconds, breaks=breaks,
                longest_ride=year_store.local_start(longest, tz).date() if longest else None,
                method=", ".join(sorted(methods)))


def render(result: Form, year: int):
    import matplotlib.pyplot as plt

    orange = year_cards.hex_color(year_cards.ORANGE)
    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 11.4), dpi=100)
        grid = fig.add_gridspec(2, 1, height_ratios=[5, 1], hspace=0.22,
                                top=0.98, bottom=0.03, left=0.08, right=0.97)
        ax = fig.add_subplot(grid[0])
        x = list(range(len(result.days)))
        for start, end in result.breaks:
            ax.axvspan((start - result.days[0]).days, (end - result.days[0]).days,
                       color="#2c2c52", linewidth=0)
        ax.bar(x, result.form, color=["#2ecc71" if v >= 0 else "#e74c3c" for v in result.form],
               width=1.0, alpha=0.55, label="Form")
        ax.plot(x, result.fitness, color=orange, linewidth=3, label="Fitness")
        ax.plot(x, result.fatigue, color="#b388ff", linewidth=1.4, alpha=0.9, label="Fatigue")
        label_box = {"boxstyle": "round,pad=0.3", "facecolor": year_cards.hex_color(year_cards.BG),
                     "edgecolor": "none", "alpha": 0.85}
        peak_day, peak = result.peak_fitness()
        peak_x = (peak_day - result.days[0]).days
        ax.annotate(f"Peak fitness\n{peak_day:%b} {peak_day.day}", (peak_x, peak),
                    xytext=(0, 34), textcoords="offset points", ha="center", fontsize=12,
                    bbox=label_box, arrowprops={"arrowstyle": "-", "color": "#cccccc"})
        if result.longest_ride:
            ride_x = (result.longest_ride - result.days[0]).days
            ax.axvline(ride_x, color="#cccccc", linestyle=":", linewidth=1)
            ax.text(ride_x, ax.get_ylim()[0], " longest ride", rotation=90, va="bottom",
                    fontsize=12, color="#cccccc", bbox=label_box)
        month_starts = [(dt.date(year, m, 1) - result.days[0]).days for m in range(1, 13)]
        ax.set_xticks(month_starts, [m[0] for m in year_metrics.MONTHS])
        ax.tick_params(labelsize=13)
        ax.set_xlim(0, len(x) - 1)
        ax.axhline(0, color="#555577", linewidth=0.8)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.grid(axis="y", alpha=0.2)
        ax.legend(loc="upper left", frameon=False, fontsize=13, ncols=3)

        zones = fig.add_subplot(grid[1])
        measured = sum(result.zone_seconds.values())
        left = 0.0
        palette = ["#5a5a8c", "#3b6fb6", "#2ecc71", "#fdae6b", "#e74c3c"]
        for (name, _, _), color in zip(ZONES, palette):
            share = result.zone_seconds[name] / measured if measured else 0.0
            zones.barh(0, share, left=left, color=color, height=0.5)
            if share >= 0.06:
                zones.text(left + share / 2, 0, f"{name} {share:.0%}", ha="center", va="center",
                           fontsize=12, color="#111122")
            left += share
        if not measured:
            zones.text(0.5, 0, "No heart-rate data", ha="center", va="center", fontsize=13,
                       color=year_cards.hex_color(year_cards.GREY))
        zones.set_xlim(0, 1)
        zones.axis("off")
        zones.set_title("Time in heart-rate zones", fontsize=13, loc="left",
                        color=year_cards.hex_color(year_cards.GREY))
    body = year_cards.figure_to_image(fig)

    peak_day, _ = result.peak_fitness()
    has_zones = sum(result.zone_seconds.values()) > 0
    stats = [
        year_cards.Stat(f"{peak_day:%b} {peak_day.day}", "peak fitness"),
        year_cards.Stat(f"{result.best_week():,.0f}", "training load in your biggest week"),
        year_cards.Stat(f"{result.easy_share():.0%}" if has_zones else "–", "of heart-rate time easy (Z1–Z2)"),
    ]
    return year_cards.render_card(
        "Form Waves", year,
        subtitle="Fitness (42-day load), fatigue (7-day load), and form; shaded weeks are breaks.",
        body=body, stats=stats, attribution=f"Data: your Strava export. Load from {result.method}.",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz, ftp=getattr(options, "ftp", None),
                     max_hr=getattr(options, "max_hr", None), rest_hr=getattr(options, "rest_hr", None))
    return render(result, year) if any(result.load) else None
