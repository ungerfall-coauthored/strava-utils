"""Import a Strava bulk export into the local SQLite store."""

from __future__ import annotations

import datetime as dt
import os
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import year_export
import year_store

BATCH_SIZE = 32


@dataclass
class ImportReport:
    activities: int = 0
    with_samples: int = 0
    without_file: int = 0
    removed: int = 0
    missing_files: list[int] = field(default_factory=list)
    errors: dict[int, str] = field(default_factory=dict)


def _parse_job(job: tuple) -> tuple:
    activity_id, filename, data, min_interval = job
    try:
        parsed = year_export.parse_activity_file(filename, data, min_interval)
    except Exception as exc:  # one bad file must not stop the import
        return activity_id, None, [], f"{type(exc).__name__}: {exc}"
    return activity_id, parsed.start_utc, parsed.samples, None


def _batches(items: list, size: int) -> Iterator[list]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def import_export(source_path: str | Path, conn: sqlite3.Connection,
                  min_interval: float = 1.0, workers: int | None = None,
                  progress: Callable[[int, int], None] | None = None) -> ImportReport:
    """Load activities.csv and every activity file so the store mirrors the export.

    Re-importing updates rows in place, deletes activities that the export no
    longer lists, and keeps earlier samples when a listed file is missing or broken.
    """
    source = year_export.ExportSource(source_path)
    try:
        activities = year_export.read_activities_csv(source.activities_csv_text())
        if not activities:
            raise ValueError("activities.csv lists no activities")
        report = ImportReport(activities=len(activities))
        with_files = []
        with conn:
            for activity in activities:
                year_store.upsert_activity(conn, activity)
                if year_export.is_supported_file(activity["filename"]):
                    with_files.append(activity)
                else:
                    report.without_file += 1
                    year_store.replace_samples(conn, activity["id"], None, [])
            # The export lists every activity, so the rest were deleted on Strava.
            report.removed = year_store.remove_activities_except(
                conn, (activity["id"] for activity in activities))

        workers = workers or min(os.cpu_count() or 1, 8)
        pool = ProcessPoolExecutor(max_workers=workers) if workers > 1 else None
        done = 0
        try:
            for batch in _batches(with_files, BATCH_SIZE):
                jobs = []
                for activity in batch:
                    data = source.read_bytes(activity["filename"])
                    if data is None:
                        report.missing_files.append(activity["id"])
                    else:
                        jobs.append((activity["id"], activity["filename"], data, min_interval))
                results = pool.map(_parse_job, jobs) if pool else map(_parse_job, jobs)
                with conn:
                    for activity_id, start, samples, error in results:
                        if error:
                            report.errors[activity_id] = error
                            continue
                        year_store.replace_samples(conn, activity_id, start, samples)
                        if samples:
                            report.with_samples += 1
                done += len(batch)
                if progress:
                    progress(done, len(with_files))
        finally:
            if pool:
                pool.shutdown()

        with conn:
            year_store.set_meta(conn, "export_path", str(Path(source_path).expanduser()))
            year_store.set_meta(conn, "imported_at",
                                dt.datetime.now(dt.timezone.utc).strftime(year_store.UTC_FORMAT))
        return report
    finally:
        source.close()
