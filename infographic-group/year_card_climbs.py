"""Climb Skyline: every climb of the year drawn as one mountain range."""

from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass

import year_cards
import year_metrics
from year_privacy import Privacy, haversine_m

MIN_LENGTH_M = 500.0
MIN_GRADE_PCT = 3.0
MAX_DIP_M = 10.0
SMOOTH_HALF_WINDOW_M = 50.0
SAME_CLIMB_M = 200.0
SAME_END_SHARE = 0.1  # the ends of a long climb may differ by this share of its length
MAX_STEP_S = 30.0
# Strava-style categories by length (m) × average gradient (%).
CATEGORIES = ((80_000, "HC"), (64_000, "Cat 1"), (32_000, "Cat 2"), (16_000, "Cat 3"),
              (8_000, "Cat 4"))
CATEGORY_COLORS = {"HC": "#d7301f", "Cat 1": "#fc4c02", "Cat 2": "#fd8d3c", "Cat 3": "#fdae6b",
                   "Cat 4": "#fdd0a2", "": "#5a5a8c"}
GRADE_BANDS = (("Descent", None, -2.0), ("Flat", -2.0, 2.0), ("2–4%", 2.0, 4.0),
               ("4–6%", 4.0, 6.0), ("6–8%", 6.0, 8.0), ("8%+", 8.0, None))


@dataclass
class Climb:
    length_m: float
    gain_m: float
    duration_s: float
    start: tuple[float, float]
    end: tuple[float, float]
    profile: list[tuple[float, float]]  # (meters from start, meters above start)
    count: int = 1

    @property
    def grade_pct(self) -> float:
        return self.gain_m / self.length_m * 100 if self.length_m else 0.0

    @property
    def score(self) -> float:
        return self.length_m * self.grade_pct

    @property
    def category(self) -> str:
        return next((name for threshold, name in CATEGORIES if self.score >= threshold), "")


def smooth(dists: list[float], eles: list[float]) -> list[float]:
    """Mean elevation within ±50 m of distance, to remove GPS and barometer noise."""
    smoothed, low, high, total = [], 0, 0, 0.0
    for d in dists:
        while high < len(dists) and dists[high] <= d + SMOOTH_HALF_WINDOW_M:
            total += eles[high]
            high += 1
        while dists[low] < d - SMOOTH_HALF_WINDOW_M:
            total -= eles[low]
            low += 1
        smoothed.append(total / (high - low))
    return smoothed


def detect(rows: list) -> list[Climb]:
    """Find climbs in samples ordered by time: (t, lat, lon, ele, dist)."""
    rows = [r for r in rows if r[3] is not None and r[4] is not None]
    if len(rows) < 2:
        return []
    dists = [r[4] for r in rows]
    eles = smooth(dists, [r[3] for r in rows])
    climbs: list[Climb] = []

    def record(start: int, peak: int) -> None:
        # Skip the flat approach: points still within 2 m of the climb's base.
        base = eles[start]
        while start < peak and eles[start + 1] <= base + 2.0:
            start += 1
        length = dists[peak] - dists[start]
        gain = eles[peak] - eles[start]
        if length < MIN_LENGTH_M or gain / length * 100 < MIN_GRADE_PCT:
            return
        climbs.append(Climb(
            length_m=length, gain_m=gain, duration_s=rows[peak][0] - rows[start][0],
            start=(rows[start][1], rows[start][2]), end=(rows[peak][1], rows[peak][2]),
            profile=[(dists[i] - dists[start], eles[i] - eles[start]) for i in range(start, peak + 1)],
        ))

    start = peak = 0
    for i in range(1, len(rows)):
        if eles[i] > eles[peak]:
            peak = i
        elif eles[peak] - eles[i] > MAX_DIP_M:
            record(start, peak)
            start = peak = i
        elif eles[i] <= eles[start]:
            # Back below the base after rising at most MAX_DIP_M, too little for a climb:
            # restart here so rolling terrain does not lengthen the next climb.
            start = peak = i
    record(start, peak)
    return climbs


def _same_climb(a: Climb, b: Climb) -> bool:
    """Both ends close; on a long climb, gentle slopes let the measured ends move further."""
    tolerance = max(SAME_CLIMB_M, SAME_END_SHARE * max(a.length_m, b.length_m))
    return (haversine_m(*a.start, *b.start) <= tolerance
            and haversine_m(*a.end, *b.end) <= tolerance)


def merge_repeats(climbs: list[Climb]) -> list[Climb]:
    """Group climbs that are the same climb ridden again; keep the fastest."""
    unique: list[Climb] = []
    for climb in sorted(climbs, key=lambda c: c.duration_s):
        for known in unique:
            if _same_climb(known, climb):
                known.count += 1
                break
        else:
            unique.append(climb)
    return sorted(unique, key=lambda c: c.score, reverse=True)


def gradient_time(rows: list) -> dict[str, float]:
    """Seconds spent moving in each gradient band."""
    rows = [r for r in rows if r[3] is not None and r[4] is not None]
    totals = {name: 0.0 for name, _, _ in GRADE_BANDS}
    if len(rows) < 2:
        return totals
    eles = smooth([r[4] for r in rows], [r[3] for r in rows])
    for i in range(1, len(rows)):
        seconds = rows[i][0] - rows[i - 1][0]
        meters = rows[i][4] - rows[i - 1][4]
        if not 0 < seconds <= MAX_STEP_S or meters < seconds * 1.0:
            continue  # paused or barely moving
        grade = (eles[i] - eles[i - 1]) / meters * 100
        for name, low, high in GRADE_BANDS:
            if (low is None or grade >= low) and (high is None or grade < high):
                totals[name] += seconds
                break
    return totals


@dataclass
class Skyline:
    climbs: list[Climb]
    gradient_seconds: dict[str, float]


def compute(conn: sqlite3.Connection, year: int, tz: dt.tzinfo) -> Skyline:
    found: list[Climb] = []
    seconds = {name: 0.0 for name, _, _ in GRADE_BANDS}
    for activity in year_metrics.year_rides(conn, year, tz, outdoor=True):
        rows = [(r["t"], r["lat"], r["lon"], r["ele"], r["dist"])
                for r in year_metrics.points(conn, activity["id"], need_position=True)]
        found.extend(detect(rows))
        for name, value in gradient_time(rows).items():
            seconds[name] += value
    return Skyline(climbs=merge_repeats(found), gradient_seconds=seconds)


def _offset(rank: int) -> int:
    """0, -1, 1, -2, 2, …: the hardest climb's summit sits in the middle of the range."""
    return (rank + 1) // 2 * (-1 if rank % 2 else 1)


def render(result: Skyline, year: int, max_climbs: int = 24):
    import matplotlib.pyplot as plt

    shown = result.climbs[:max_climbs]  # hardest first
    longest = max((c.length_m for c in shown), default=1.0)
    white = year_cards.hex_color(year_cards.WHITE)
    with year_cards.dark_style():
        fig = plt.figure(figsize=(9.6, 11.6), dpi=100)
        grid = fig.add_gridspec(3, 1, height_ratios=[4.2, 0.9, 0.8], hspace=0.1,
                                top=0.98, bottom=0.03, left=0.03, right=0.97)
        ax = fig.add_subplot(grid[0])
        for rank in reversed(range(len(shown))):  # draw the hardest last, in front
            climb = shown[rank]
            width = 1.2 + 2.4 * climb.length_m / longest
            # Summits are evenly spaced, so their numbers never overlap.
            summit = _offset(rank) * 0.75
            xs = [summit - width * (1 - d / climb.length_m) for d, _ in climb.profile]
            ys = [e for _, e in climb.profile]
            ax.fill_between(xs, 0, ys, color=CATEGORY_COLORS[climb.category], alpha=0.92,
                            linewidth=0)
            ax.plot(xs, ys, color="#f0f0f0", linewidth=0.8, alpha=0.8)
            if rank < 3:
                ax.text(summit, climb.gain_m, f"{rank + 1}", ha="center", va="bottom",
                        fontsize=15, fontweight="bold", color=white)
        ax.set_ylim(0, max((c.gain_m for c in shown), default=1) * 1.12)
        ax.axis("off")

        top = fig.add_subplot(grid[1])
        top.axis("off")
        for rank, climb in enumerate(shown[:3]):
            repeat = f" · ridden ×{climb.count}" if climb.count > 1 else ""
            top.text(0.02, 0.85 - rank * 0.36,
                     f"{rank + 1}.  {climb.category or 'Uncategorized'} · {climb.length_m / 1000:.1f} km at "
                     f"{climb.grade_pct:.1f}% · +{climb.gain_m:,.0f} m{repeat}",
                     fontsize=14, color=white, va="center", transform=top.transAxes)

        bands = fig.add_subplot(grid[2])
        total = sum(result.gradient_seconds.values()) or 1.0
        left = 0.0
        palette = ["#3b6fb6", "#5a5a8c", "#fdd0a2", "#fdae6b", "#fc4c02", "#d7301f"]
        for (name, _, _), color in zip(GRADE_BANDS, palette):
            share = result.gradient_seconds[name] / total
            bands.barh(0, share, left=left, color=color, height=0.5)
            if share >= 0.06:
                bands.text(left + share / 2, 0, f"{name}\n{share:.0%}", ha="center", va="center",
                           fontsize=12, color="#111122")
            left += share
        bands.set_xlim(0, 1)
        bands.axis("off")
        bands.set_title("Time by gradient", fontsize=13, loc="left",
                        color=year_cards.hex_color(year_cards.GREY))
    body = year_cards.figure_to_image(fig)

    categorized = [c for c in result.climbs if c.category]
    hardest = result.climbs[0].category or "Uncat." if result.climbs else "–"
    repeated = max(result.climbs, key=lambda c: c.count, default=None)
    stats = [
        year_cards.Stat(str(sum(c.count for c in categorized)), "categorized climbs ridden"),
        year_cards.Stat(hardest, "hardest climb"),
        year_cards.Stat(f"×{repeated.count}" if repeated else "–", "most repeated climb"),
    ]
    return year_cards.render_card(
        "Climb Skyline", year,
        subtitle="Every climb you rode this year, hardest in front, colored by category.",
        body=body, stats=stats, attribution="Data: your Strava export. Climbs: ≥500 m at ≥3%.",
    )


def build(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy, options=None):
    result = compute(conn, year, tz)
    return render(result, year) if result.climbs else None
