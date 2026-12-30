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

| Tier | Source | Cost for a year |
|---|---|---|
| Export | Your Strava account archive (Settings → My Account → "Download your account"), including your activity files | one download |
| Summary | `GET /athlete/activities` (the endpoint `strava_client.get_today_ride` calls for one day) with the year's `after` and `before`, paged with `per_page=200` until a page comes back empty | a few requests |
| Detail | `strava_client.get_activity_detail` (`include_all_efforts=true`) | one request per activity |
| Streams | `strava_client.get_streams` | one request per activity |
| Shared files | FIT or GPX files that partners choose to send you | one file per partner and ride |

Strava's default per-application read limit is 100 requests per 15 minutes and
1,000 per day. Limits belong to the application that issued the token, so read
the `X-ReadRateLimit-Limit` and `X-ReadRateLimit-Usage` response headers and
throttle requests.

**API Policy:** Strava's [API Policy](https://www.strava.com/legal/api_policy)
(effective June 1, 2026) lets an app show API data only to the athlete it
belongs to (Section 2.3), forbids scraping and long-term archives of API data
(Section 5.5), and allows caching for at most seven days (Section 6.2). Keep
`activity_cache` (`db.py`) short-lived. Read multi-year history from your
account export, whose activity files hold the recorded samples behind the
streams, and use the API only for fields the export lacks.

**Scopes:** with `activity:read`, the API omits "Only You" activities and
privacy-zone data, so totals can differ from Strava's report.
`activity:read_all` includes both; trim privacy zones from maps before sharing.

**Partners' rides:** ideas 7 and 9 need other riders' activities. The
repository's `BrowserSession` lookups scrape Strava pages, which Section 5.5
forbids, and Section 2.3 forbids showing other users' Strava Data. Build these
ideas from activity files that partners choose to share; see
[Community infographic ideas](community-infographic-ideas.md#data-access).

## Overview

| # | Infographic | Question it answers | Data tier |
|---|---|---|---|
| 1 | New Roads Atlas | How much of the year was exploration? | Summary or streams |
| 2 | Climb Skyline | Which climbs shaped the year? | Streams |
| 3 | Ride Rhythm Clock | When do you ride? | Summary |
| 4 | Daylight and Temperature | In what conditions do you ride? | Summary and detail |
| 5 | Form Waves | When were you fittest? | Streams, summary fallback |
| 6 | Segment Progress Strips | Are you faster on your regular segments? | Detail |
| 7 | Crew Constellation | Who do you actually ride with? | Summary, streams, shared files |
| 8 | Drafting Dividend | What is riding in a group worth? | Summary |
| 9 | Rivalry Cards | Who wins the climbs on shared rides? | Shared files |
| 10 | Garage Odometer | Which bike carried the year? | Summary and gear |

## Ideas

### 1. New Roads Atlas

- **Shows:** every track of the year on one map, each road colored by the month
  you first rode it and repeats in grey; a curve of cumulative unique road
  distance; the share of distance on roads new to you and the most repeated
  corridor.
- **Data:** summary `map.summary_polyline` for a quick version, `latlng`
  streams for precision. Seed the grid with earlier years' tracks from your
  account export so regular roads do not count as new.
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
- **Build on:** details fetched when rendering and cached for at most seven
  days.

### 7. Crew Constellation

- **Shows:** a network with you in the center and riding partners as avatar
  nodes; edge thickness is shared distance and node rings count shared rides;
  monthly solo versus group distance; the date each partner first rode with
  you. Unlike Strava's podium, it measures riding together rather than totals.
- **Data:** summary `athlete_count > 1` for candidate group rides, your
  `latlng` streams, and files that partners share.
- **Build on:** `strava_scraper.gps_similarity` to match shared files to your
  rides, and `layout_composer._circle_crop` for photos that partners provide.
  See partners' rides above.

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
- **Data:** time, distance, altitude, and position samples for each shared
  ride: yours from streams or export files, and your partner's from a file
  they share.
- **Build on:** `strava_client.summarize_streams_aligned` extended with `time`
  and `altitude`, and the climb detection from idea 2. See partners' rides
  above.

### 10. Garage Odometer

- **Shows:** an odometer per bike with yearly distance and share, sport-type
  split, and busiest month; a service forecast from wear intervals you
  configure, such as chains or tires, labeled as an estimate.
- **Data:** summary `gear_id` and `sport_type`; bike names and lifetime
  distance from `GET /gear/{id}`.
- **Build on:** `layout_composer` drawing helpers and icons.

## Suggested order

1. Build ideas 3, 8, and 10 first; they need only activity summaries (plus one
   gear lookup per bike for idea 10).
2. Add your account export, details, and streams for ideas 1, 2, 4, 5, and 6.
3. Set up file sharing with partners before ideas 7 and 9.

## Implementation status

The year-in-review tools live in `year-in-review/`, separate from the
group-ride infographic in `infographic-group/`, and import nothing from it. The
modules named above (`strava_client`, `db.py`, `strava_scraper`, the
renderers, and `layout_composer`) belong to the group-ride tool and only
illustrate techniques.

The first build uses only the athlete's own data. Two cards replace the ideas
that need partners' rides: **Compass and Range** (the direction and distance
of each ride's farthest point from home, instead of Crew Constellation) and
**Most-Loved Rides** (rides ranked by kudos, comments, and photos, instead of
Rivalry Cards).

| Card | Status |
|---|---|
| New Roads Atlas, Climb Skyline, Ride Rhythm Clock, Daylight and Temperature, Form Waves, Compass and Range, Garage Odometer | Built from the account export: `python year.py cards` (see the README) |
| Segment Progress Strips, Drafting Dividend, Most-Loved Rides | Planned; they need fields that only the Strava API provides, read through the athlete's own API application |
