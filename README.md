# strava-utils
A set of automation scripts to work with Strava API

## Year in review from your own data

The year-in-review tools in `year-in-review/` read your Strava bulk export
(strava.com → Settings → My Account → "Download your account"), not the Strava
API. They are separate from the group-ride infographic in `infographic-group/`.
Run them from `year-in-review/`:

```bash
python -m pip install -r requirements.txt
python year.py import ~/path/to/export.zip  # activities.csv plus FIT/GPX/TCX files
python year.py home                          # list the places that plots hide
python year.py cards --year 2026             # 1080×1920 cards in ../output/year-2026/
python year.py classic --year 2026           # strava_py plots in ../output/year-2026/
```

- The database holds your full GPS history. It lives outside the repository at
  `~/.local/share/strava-utils/strava-export.db` (under `$XDG_DATA_HOME` if
  set) and is created readable only by you; change it with `--db` or
  `STRAVA_UTILS_DB`. Importing a newer export makes the database match it, so
  activities deleted on Strava disappear.
- Tracks never come within 1 km (`--privacy-radius`) of a place where 3 or more
  of your activities start or end, such as home or work. `python year.py home`
  lists these places; pass `--home LAT,LON` (repeatable) to choose them
  yourself. Each hidden area is 1.5 times that radius and shifted at random by
  up to half of it, so the gap in the tracks is not centered on the place.
- The shift comes from a secret kept in the database. Keep using the same
  database: a new one shifts the hidden areas elsewhere, and images made from
  both would narrow down where the places are.
- Track plots stop with an error when no place is found; `--privacy-radius 0`
  draws tracks unmasked.
- Local times use `--timezone`, `STRAVA_UTILS_TZ`, or the system time zone.
- `cards` renders New Roads Atlas, Climb Skyline, Ride Rhythm Clock, Daylight
  and Temperature, Form Waves, Compass and Range, and Garage Odometer; pick
  some with `--only`. Form Waves accepts `--ftp`, `--max-hr`, and `--rest-hr`;
  Garage Odometer accepts `--chain-km` and `--tire-km`.
- `classic` renders the [strava_py](https://github.com/marcusvolz/strava_py)
  facets, map, elevations, landscape, calendar, and dumbbell plots.

## Docs

- [Year-in-review infographic ideas](docs/year-in-review-infographic-ideas.md)
- [Community infographic ideas](docs/community-infographic-ideas.md)
