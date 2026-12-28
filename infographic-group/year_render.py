"""Render the year-in-review cards to PNG files."""

from __future__ import annotations

import datetime as dt
import importlib
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from year_privacy import Privacy

CARDS = ("new-roads", "climbs", "rhythm", "daylight", "form", "compass", "garage")


@dataclass(frozen=True)
class CardOptions:
    ftp: float | None = None
    max_hr: float | None = None
    rest_hr: float | None = None
    chain_km: float = 3000.0
    tire_km: float = 5000.0


def render_cards(conn: sqlite3.Connection, year: int, tz: dt.tzinfo, privacy: Privacy,
                 out_dir: str | Path, names: Iterable[str] = CARDS,
                 options: CardOptions = CardOptions()) -> tuple[list[Path], list[str]]:
    """Write ``<year>-<card>.png`` files; returns (written paths, cards without data)."""
    names = list(names)
    unknown = sorted(set(names) - set(CARDS))
    if unknown:
        raise ValueError(f"Unknown cards: {', '.join(unknown)}")
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    written, skipped = [], []
    for name in names:
        module = importlib.import_module(f"year_card_{name.replace('-', '_')}")
        image = module.build(conn, year, tz, privacy, options)
        if image is None:
            skipped.append(name)
            continue
        path = out_dir / f"{year}-{name}.png"
        image.save(path, "PNG", optimize=True)
        written.append(path)
    return written, skipped
