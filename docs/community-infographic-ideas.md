# Community infographic ideas

Ten infographic ideas for a ride group of about ten people who plan rides in a
WhatsApp group. They describe the group rather than one rider, and they avoid
repeating Strava's Year in Sport cards, the existing group-ride infographic,
and the personal ideas in
[Year-in-review infographic ideas](year-in-review-infographic-ideas.md).

## Data access

Strava's [API Policy](https://www.strava.com/legal/api_policy) (effective
June 1, 2026) limits what a group tool can take from Strava:

- An app may show Strava API data only to the athlete it belongs to, even when
  the data is public on Strava (Section 2.3). Section 6.1 adds an
  athlete-capacity condition that is hard to reconcile with Section 2.3, so
  confirm with Strava before relying on it.
- Scraping Strava pages and building long-term archives of API data are not
  allowed, and API data may be cached for at most seven days (Sections 5.5 and
  6.2). The repository's `BrowserSession` rider lookups, which the existing
  group-ride infographic uses, scrape Strava pages.

The ideas therefore use three sources:

| Source | What it provides | Covers |
|---|---|---|
| Your Strava data | your rides, including `athlete_count` (the number of athletes Strava grouped into the activity, you included) | you |
| Shared ride files | FIT or GPX files that members choose to send, from their bike computer or from Strava's "Export Original" or "Export GPX" on their own activity | members who opt in |
| Group sources | a WhatsApp chat export, historical weather and forecasts (Open-Meteo), and places (OpenStreetMap) | the group |

Cards built only from your rides contain only your data; anything about other
members should come from files they share. Agree on this with the group before
collecting files or chat exports, keep them out of this public repository, trim
tracks near home addresses before posting, and let anyone opt out. This summary
is for planning, not legal advice; read the policy before building.

## Overview

| # | Infographic | Question it answers | Sources |
|---|---|---|---|
| 1 | Route Library | Which routes are ours? | Your rides |
| 2 | Route Records | When did we ride each route best? | Your rides, weather |
| 3 | Turnout Planner | When do most riders show up? | Your rides, chat |
| 4 | Coffee Atlas | Where do we stop? | Your rides, OpenStreetMap |
| 5 | Headwind Hall of Fame | Which conditions did we ride through? | Your rides, weather |
| 6 | Plan vs. Ride | Do our plans turn into rides? | Chat, your rides |
| 7 | Elastic Band | Where did the group split and regroup? | Shared files |
| 8 | Pull Chart | Who did the work at the front? | Shared files |
| 9 | Season Awards | What is each member's strength? | Shared files, chat |
| 10 | Weekly Digest | What happened this week? | All sources |

## Ideas

### 1. Route Library

- **Shows:** a poster of the group's regular routes as small multiples, each
  with a mini map, elevation silhouette, distance and climbing, number of group
  rides, usual turnout, and the months it is ridden. Members can vote on route
  names in the chat.
- **Data:** your rides with `athlete_count > 1`, clustered by GPS overlap.
- **Build on:** `strava_scraper.gps_similarity` (a pure function that does not
  scrape), `map_renderer`, and `elevation_renderer`.

### 2. Route Records

- **Shows:** one card per regular route with its fastest group ride, biggest
  turnout, and coldest, hottest, and windiest rides; a dot timeline of every
  ride on the route shows whether the group is getting faster.
- **Data:** for each route from idea 1, your `average_speed`, `athlete_count`,
  `start_date_local`, and `average_temp`, plus hourly wind from Open-Meteo's
  historical weather API (a new external service). Your speed stands in for
  the group's.
- **Build on:** the route clusters from idea 1.

### 3. Turnout Planner

- **Shows:** average turnout by weekday and start time, by month, and by
  temperature or rain, with a suggestion such as "Saturday 07:30 draws two
  more riders than Sunday 09:00".
- **Data:** `athlete_count` and `start_date_local` from your rides, which count
  only riders who recorded on Strava and were grouped with you; optionally,
  ride polls from the chat export.
- **Build on:** a matplotlib heatmap in the renderers' dark theme.

### 4. Coffee Atlas

- **Shows:** a map of the group's café stops sized by visits, with the average
  stop length, the favorite stop per season, and coffee stops per 100 km.
- **Data:** stops on your group rides, found from the `moving` stream or from
  gaps in the `time` stream when auto-pause stops recording, and total stopped
  time from `elapsed_time` minus `moving_time`; place names from OpenStreetMap
  (`amenity=cafe`) or from a chat vote.
- **Build on:** grid cells like `strava_scraper._build_bucket_index` to cluster
  stop locations, and `map_renderer`.

### 5. Headwind Hall of Fame

- **Shows:** each group ride's route colored by headwind, tailwind, and
  crosswind, plus a season board of the windiest, coldest, and wettest rides
  the group finished together.
- **Data:** your `latlng` and `time` streams, and hourly wind, temperature, and
  precipitation from Open-Meteo's historical weather API.
- **Build on:** `map_renderer`, with each route segment colored by the wind
  component along its bearing.

### 6. Plan vs. Ride

- **Shows:** a calendar of ride calls from the chat matched to rides that
  happened: ridden as planned, cancelled (with that day's weather), or
  spontaneous; the group's average start delay versus the announced time.
- **Data:** a WhatsApp chat export (announcements, polls, and location pins)
  joined with your rides by date. Report group totals only, not who skipped.
- **Build on:** a small chat-export parser; export formats differ by phone
  platform and language.

### 7. Elastic Band

- **Shows:** the distance between the first and last rider through the ride,
  drawn above the elevation profile, with splits on climbs and regroups at
  stops labeled; optionally a short animation of rider dots for the chat.
- **Data:** members' shared files for the ride, aligned by timestamp and
  projected onto the route.
- **Build on:** distance alignment like
  `strava_client.summarize_streams_aligned`, and `elevation_renderer`.

### 8. Pull Chart

- **Shows:** estimated time at the front per rider, and a route map colored by
  who led each section.
- **Data:** shared files with timestamps. Count a rider as leading only when
  they are ahead of everyone by more than GPS error (around 10 m) for a whole
  window, such as 30 seconds; shared power data helps confirm pulls.
- **Build on:** the alignment from idea 7. This idea is experimental; label
  the results as estimates.

### 9. Season Awards

- **Shows:** one award card per member so everyone wins something, such as
  Metronome (steadiest pace on flat roads), Mountain Goat (fastest on the
  group's climbs), Early Bird (most dawn starts), Diesel (most time at the
  front), Organizer (most ride calls), and Photographer (most photos posted).
- **Data:** a season of shared files plus counts from the chat export; give
  each member a different award, choosing the one where they rank highest.
- **Build on:** the card layout and `layout_composer._circle_crop` for photos
  that members provide.

### 10. Weekly Digest

- **Shows:** a Monday card with the week's group rides, turnout, distance
  ridden together, route and café of the week, the windiest moment, the next
  milestone (such as the 100th group ride), members' anniversaries in the
  group, and the weekend forecast for the usual meeting point.
- **Data:** your rides, the chat export (join dates come from its join
  messages), an Open-Meteo forecast, and shared files when available.
- **Build on:** the calculations from the other ideas, in a 1080 × 1920
  portrait card that reads well on phones.

## Suggested order

1. Build ideas 1–5 first; they need only your rides plus public weather and
   map data.
2. Add a chat-export parser for ideas 6 and 10.
3. Agree on file sharing with the group before ideas 7–9.
