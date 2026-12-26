# Year-in-review infographic ideas

Ten infographic concepts for a yearly recap built from Strava data with this
repository's tooling. Each one complements Strava's Year in Sport report
instead of restyling a card the report already has.

## Already in Strava's Year in Sport

Do not rebuild these cards:

- annual totals (active days, time, distance, elevation) with change versus
  the previous year;
- active days and active hours per month;
- top sports by distance or time;
- a percentile badge for ride distance;
- a friendly-competition podium of annual ride distance;
- longest ride and distance PR times;
- a laurel achievement count;
- lifetime totals, kudos given, and sports tracked.

## Data sources

| Tier | Source in this repository | Requests for a year |
|---|---|---|
| Summary | `GET /athlete/activities` (the endpoint `strava_client.get_today_ride` calls for one day) with the year's `after` and `before`, paged with `per_page=200` until a page comes back empty | a few pages |
| Detail | `strava_client.get_activity_detail` (`include_all_efforts=true`) | one per activity |
| Streams | `strava_client.get_streams` | one per activity |
| Riders | `strava_scraper.BrowserSession` profile, detail, and stream lookups | one page load per profile or activity, plus one stream fetch per activity |

Strava's default per-application read limit is 100 requests per 15 minutes and
1,000 per day. Limits belong to the application that issued the token, so read
the `X-ReadRateLimit-Limit` and `X-ReadRateLimit-Usage` response headers and
throttle the backfill. Backfill details and streams once into the
`activity_cache` table (`db.py`) and render from the cache.

**Scopes:** with `activity:read`, the API omits "Only You" activities and
privacy-zone data, so totals can differ from Strava's report.
`activity:read_all` includes both; trim privacy zones from maps before sharing.

**Rider history limit:** `get_activities_on_date` reads only the activities
that a rider's profile page preloads, so it cannot reach most of a past year.
Ideas 7 and 9 can start from earlier runs: `scraped_activities` lists the rider
activities found for each date, and `similarity_cache` stores their GPS overlap
scores against each run's reference activity (a match scores at least
`--min-similarity`). Full-year coverage needs a new history source, such as the
group members that your own activity pages link to for activities with
`athlete_count > 1`, read through the browser session. These ideas use other
athletes' activities and avatars: limit them to activities visible to your
session and get consent before sharing.

## Overview

| # | Infographic | Question it answers | Data tier |
|---|---|---|---|
| 1 | New Roads Atlas | How much of the year was exploration? | Summary or streams |
| 2 | Climb Skyline | Which climbs shaped the year? | Streams |
| 3 | Ride Rhythm Clock | When do you ride? | Summary |
| 4 | Daylight and Temperature | In what conditions do you ride? | Summary and detail |
| 5 | Form Waves | When were you fittest? | Streams, summary fallback |
| 6 | Segment Progress Strips | Are you faster on your regular segments? | Detail |
| 7 | Crew Constellation | Who do you actually ride with? | Summary, streams, riders |
| 8 | Drafting Dividend | What is riding in a group worth? | Summary |
| 9 | Rivalry Cards | Who wins the climbs on shared rides? | Riders' streams |
| 10 | Garage Odometer | Which bike carried the year? | Summary and gear |

## Ideas

### 1. New Roads Atlas

- **Shows:** every track of the year on one map, each road colored by the month
  you first rode it and repeats in grey; a curve of cumulative unique road
  distance; the share of distance on roads new to you and the most repeated
  corridor.
- **Data:** summary `map.summary_polyline` for a quick version, `latlng`
  streams for precision. Seed the grid with earlier years' tracks so regular
  roads do not count as new.
- **Build on:** grid cells like `strava_scraper._build_bucket_index` (about
  100 m) to mark first visits; `map_renderer` for OpenStreetMap tiles.

### 2. Climb Skyline

- **Shows:** every detected climb drawn as a silhouette in one panoramic
  "mountain range", hardest in front; climb counts by category (Cat 4 to HC);
  time spent in each gradient band.
- **Data:** `distance`, `altitude` (or `grade_smooth`), and `time` streams.
- **Build on:** detect sustained climbs (for example, at least 500 m at 3% or
  more) and score them by length × average gradient; reuse the gradient-fill
  style of `elevation_renderer`.

### 3. Ride Rhythm Clock

- **Shows:** a 24-hour radial clock with one ring per weekday, shaded by hours
  ridden in each slot; a persona headline such as "Saturday sunrise rider",
  the weekday/weekend split, and the earliest start and latest finish.
- **Data:** summary `start_date_local` and `elapsed_time`; spread each ride
  across the hours it covers.
- **Build on:** matplotlib polar axes in the renderers' dark theme.

### 4. Daylight and Temperature

- **Shows:** date on the x-axis and time of day on the y-axis, a shaded
  sunrise-to-sunset band, and each ride as a bar from start to finish colored
  by temperature; callouts for hours ridden in darkness and the coldest and
  hottest rides.
- **Data:** summary `start_date_local`, `elapsed_time`, and `start_latlng`;
  detail `average_temp` or the `temp` stream when the device records
  temperature.
- **Build on:** sunrise and sunset from `start_latlng` with a small
  solar-position helper or the `astral` package (new dependency).

### 5. Form Waves

- **Shows:** fitness (42-day exponentially weighted training load), fatigue
  (7-day), and form (fitness minus fatigue) across the year, annotated with
  peak form, the heaviest training block, the longest ride, and breaks; a
  donut of time in heart-rate or power zones.
- **Data:** `heartrate`, `watts`, and `time` streams for TRIMP or TSS; a
  summary fallback from `suffer_score`, `weighted_average_watts`, or
  `average_heartrate` with `moving_time`.
- **Build on:** zones from `GET /athlete/zones` (requires `profile:read_all`)
  or a configured maximum heart rate and FTP; `chart_renderer` styling.

### 6. Segment Progress Strips

- **Shows:** one strip per most-ridden segment; each dot is an attempt placed
  by date and time, with PRs highlighted; labels for attempt count and
  first-to-best improvement.
- **Data:** detail `segment_efforts` (`segment.id`, `elapsed_time`,
  `start_date_local`, `pr_rank`), which `get_activity_detail` already
  requests.
- **Build on:** cached details in `activity_cache`.

### 7. Crew Constellation

- **Shows:** a network with you in the center and riding partners as avatar
  nodes; edge thickness is shared distance and node rings count shared rides;
  monthly solo versus group distance; the date each partner first rode with
  you. Unlike Strava's podium, it measures riding together rather than totals.
- **Data:** summary `athlete_count > 1` for candidate group rides, `latlng`
  streams, and partners' activities.
- **Build on:** the `riders`, `scraped_activities`, and `similarity_cache`
  tables; `strava_scraper.gps_similarity`; avatars from
  `riders/<id>/avatar.jpg` with `layout_composer._circle_crop`. Subject to the
  rider history limit above.

### 8. Drafting Dividend

- **Shows:** solo versus group dumbbells per terrain band (flat, rolling, and
  hilly by meters climbed per kilometer) for average speed, heart rate, power,
  and speed per heartbeat, with a headline such as "+X km/h at −Y bpm in a
  group".
- **Data:** summary `average_speed`, `average_heartrate`,
  `total_elevation_gain`, and `distance`, plus `average_watts` only when
  `device_watts` is true (estimated power is modeled from speed and gradient,
  so it cannot show a drafting benefit); the group label from
  `athlete_count > 1` or idea 7 matches.
- **Build on:** your own activities only. Show ride counts per band and skip
  bands with too few rides.

### 9. Rivalry Cards

- **Shows:** one trading card per regular partner with shared rides and
  distance, climbs won (faster ascent of the same climb), fastest flat
  kilometer, and a season score such as "climbs 14–9". It compares efforts on
  shared roads rather than annual totals.
- **Data:** both riders' `time`, `distance`, `altitude`, and `latlng` streams
  for shared rides; partners' streams via `BrowserSession.get_streams`.
- **Build on:** `strava_client.summarize_streams_aligned` extended with `time`
  and `altitude`, and the climb detection from idea 2. Subject to the rider
  history limit above.

### 10. Garage Odometer

- **Shows:** an odometer per bike with yearly distance and share, sport-type
  split, and busiest month; a service forecast from wear intervals you
  configure, such as chains or tires, labeled as an estimate.
- **Data:** summary `gear_id` and `sport_type`; bike names and lifetime
  distance from `GET /gear/{id}`.
- **Build on:** `layout_composer` drawing helpers and icons.

## Suggested order

1. Add a cached yearly backfill of summaries, then build ideas 3, 8, and 10,
   which need only summaries (plus one gear lookup per bike for idea 10).
2. Add details and streams for ideas 1, 2, 4, 5, and 6.
3. Solve rider history before ideas 7 and 9.
