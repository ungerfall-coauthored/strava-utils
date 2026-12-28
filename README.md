# strava-utils
A set of automation scripts to work with Strava API

## Year in review from your own data

The year-in-review tools read your Strava bulk export (strava.com → Settings →
My Account → "Download your account"), not the Strava API. Run them from
`infographic-group/`:

```bash
python -m pip install -r requirements.txt
python year.py import ~/path/to/export.zip  # activities.csv plus FIT/GPX/TCX files
python year.py home                          # show the home area that maps hide
python year.py classic --year 2026           # strava_py plots in ../output/year-2026/
```

- The database holds your full GPS history and lives outside the repository at
  `~/.local/share/strava-utils/strava-export.db`; change it with `--db` or
  `STRAVA_UTILS_DB`.
- Track points within 1 km of the detected home are never drawn; adjust with
  `--privacy-radius` or `--home LAT,LON`.
- Local times use `--timezone`, `STRAVA_UTILS_TZ`, or the system time zone.
- `classic` renders the [strava_py](https://github.com/marcusvolz/strava_py)
  facets, map, elevations, landscape, calendar, and dumbbell plots.

## Docs

- [Year-in-review infographic ideas](docs/year-in-review-infographic-ideas.md)
- [Community infographic ideas](docs/community-infographic-ideas.md)
