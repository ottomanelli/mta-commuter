---
name: mta-commuter
description: >
  NYC commuter transit: LIRR, Metro-North, and Subway schedules, trip planning,
  and service alerts. Use when the user asks about train departures, arrivals,
  commute times, trip options, or service disruptions.
  Also for multi-leg trip planning between locations, finding nearby stations
  across all systems, alternatives to a specific train, or following a train
  for its track and delays.
  Triggers on "LIRR", "Metro-North", "MNR", "subway", "train schedule",
  "train times", "train home", "get me to", "how do I get to", "trip from",
  "alternatives", "track alert", "follow my train", "watch my train",
  "tell me the track", "nearby stations", "commute", "train options",
  "service alerts", "MTA".
version: 1.0.0
metadata:
  openclaw:
    emoji: "🚆"
    homepage: "https://github.com/ottomanelli/mta-commuter"
    requires:
      bins:
        - python3
    install:
      pip:
        - gtfs-realtime-bindings
---

## Instructions

Look up LIRR, Metro-North, and NYC Subway schedules with live delay data using `scripts/mta.py`. Uses MTA GTFS static feeds and GTFS-RT real-time APIs (no API key required). Requires the `gtfs-realtime-bindings` pip package (auto-installed via ClawHub; otherwise `pip install -r requirements.txt`).

Run from the skill directory (`skills/mta/`):

### Direct schedule lookup (LIRR or Metro-North)

```bash
python3 scripts/mta.py lirr "<origin>" "<destination>" --date YYYY-MM-DD --time HH:MM
python3 scripts/mta.py mnr "<origin>" "<destination>" --date YYYY-MM-DD --time HH:MM
```
- `--date` and `--time` default to now if omitted.
- Station names are fuzzy-matched. Common LIRR codes: NHP (New Hyde Park), NYK (Penn Station), JAM (Jamaica), ATL (Atlantic Terminal). Common MNR codes: GCT (Grand Central), WP (White Plains), HM (Harlem-125 St).
- Add `--json` for machine-readable output, `--count N` to change result count (default 5).
- Real-time delay data is automatically included for today's lookups. Use `--no-live` to show schedule only.

### Live subway arrivals at a station

```bash
python3 scripts/mta.py subway "<station>"                  # every line there
python3 scripts/mta.py subway "34 St-Penn Station" --lines A,C,E
```
- The next trains from the MTA's live subway feeds: line, where the train ends (which says which way it runs), minutes away and the clock time.
- Station names are fuzzy-matched. Where several stations share a name (34 St-Penn Station is one on the A/C/E and one on the 1/2/3), all are looked at together.
- `--count N` (default 8), `--within MIN` (default 30), `--json`.
- If a line's feed cannot be read or has stopped updating, that is said (a `Warning:` line, or `problems` in the JSON) and its trains are missing from the list. Say so; do not guess times for it.

### The subway from where you are to a rail station

```bash
python3 scripts/mta.py subway-to --from 40.7411,-73.9897            # the settings choose the station
python3 scripts/mta.py subway-to "Atlantic Terminal" --from work    # a station named in the request wins
python3 scripts/mta.py subway-to --from 40.7411,-73.9897 --entered "Atlantic Terminal"
python3 scripts/mta.py subway-to --from work --home "New Hyde Park" --order rail_train   # by the train home each way makes
```
- For "I'm heading home" or "get me to Penn" in the city. From a position, the live trains that stop at a subway station within walking reach of the rider, after they can walk to it, and then at a subway station within walking reach of the rail station: the line, where to board, the walk, when it leaves, where to get off, the walk from there, and when they are at the rail station.
- Both ends are found by distance, not from a list: a train that stops a few streets from the rail station counts (the F or M to 34 St-Herald Sq for Penn Station), and how far is a setting. Any LIRR or Metro-North station can be named.
- A way is one train, or two with one change. Where trains can be changed and how long a change takes come from the MTA's timetable, not a list kept here. A way with a change is only offered when a rule in the settings says so, and it says which ("less walking", "makes an earlier train", "no single train does it"). When nothing does it, that is said. Do not make a way up.
- The walk all the way is given too ("on foot to Penn Station: about 17 min"), measured in a straight line and lengthened for streets: an estimate.
- Settings, in `data/subway_settings.json` (copy `data/subway_settings.json.example`); a flag changes one for a single call:

| Setting | Flag | What it does |
|---|---|---|
| `station_choice` | `--station-choice` | `preferred`: always the preferred station. `entered`: the one passed as `--entered` (where the rider came into the city today); without it the preferred station, and the answer says so. `soonest`: whichever of `city_stations` is reached first |
| `preferred_station` | `--preferred-station` | The station `preferred` means |
| `city_stations` | | The stations `soonest` chooses among |
| `max_walk_miles` | `--max-walk` | The longest walk to a subway station, straight line |
| `max_walk_out_miles` | `--max-walk-out` | The longest walk from the subway to the rail station, straight line |
| `order` | `--order` | `soonest` at the rail station first; `least_walk`; or `rail_train`: the way whose rail ride is home first, and among the ways that make the same ride the least walking (both walks counted). `rail_train` needs `home_station` |
| `home_station` | `--home` | The rail station ridden home to. With it, each way names the rail ride it makes, the minutes to spare at the station and when it is home |
| `rail_max_changes` | `--rail-changes` | `1`: the ride home may change rail trains once, at any station both trains stop at (Jamaica, say), found from the timetable. `0`: a train straight to the home station only |
| `rail_change_saves_min` | | A ride home with a change is named in place of a straight train only when it is home at least this many minutes sooner |
| `rail_late_chances` | | A rail train listed late may make the time up, so rides are planned on timetable times. `true`: a ride home sooner that only works if a train stays late is still mentioned, as "a chance", beside the ride planned on. `false`: never mentioned |
| `rail_change_min` | | Minutes a change of rail train needs |
| `max_changes` | `--max-changes` | `1`: ways with one change may be offered, by the three rules below. `0`: one train only |
| `change_if_walk_over_min` | | Offer a change when every single train needs more walking than this many minutes (both walks counted) and the change needs less, by more than `same_walk_min`. `null`: never for this |
| `change_for_earlier_rail` | | Offer a change when it makes an earlier rail train than any single train. Needs `home_station` |
| `change_if_no_single_train` | | Offer changes when no single train does it |
| `change_spare_min` | | Minutes added to the least time the timetable gives for a change |
| `same_walk_min` | | Walks within this many minutes of the least are counted as the same; among them the way at the rail station first comes first |
| `rail_spare_min` | | Minutes needed at the rail station before a train can be made |
| `within_min` | `--within` | Only trains leaving within this many minutes |
| `walk_mph`, `walk_detour`, `platform_min` | | Walking speed, how much longer streets are than a straight line, minutes from street to platform |

- An unknown setting or choice is refused with an error, not ignored.
- `python3 scripts/mta.py subway-settings` prints every setting as JSON (as it is, which are saved, the defaults, the choices). `--set name=value` changes one and `--unset name` puts one back to its default; a change that cannot stand is refused and nothing is written. When the rider asks to change how ways are chosen ("stop offering changes", "I will walk up to a mile"), use this.
- `--count N` (default 5), `--json`. Feeds that fail are reported as with `subway`.

### Heading home from the city

For "I'm heading home", "get me home" or "which train can I make", said in the city.

1. Where the rider is: a position your setup gives you for this request, or a place they name. With neither, ask. Never guess a position and never use an old one.
2. `python3 scripts/mta.py subway-to --from <lat,lon>`. Add a station if they named one. Add `--entered "<station>"` only if you know where they came into the city today. If `home_station` is not in the settings, add `--home "<their home station>"`.
3. The first way listed is the one to give; the settings have already put them in the rider's order. Do not reorder them or pick another.
4. Say it in two or three sentences, in this order: the walk and the subway (line, which way it runs, where to board, when it leaves); a change of subway if there is one (where, to which line, when it leaves); where to get off and when they are at the rail station; the rail train it makes (when it leaves, minutes to spare, a change of rail train if there is one, when they are home). Then the next way in one clause, in case they miss the first.

- "a chance" under a way is a rail train that only works if it stays late. Mention it after the ride named, as a chance, with how late it is now. Never give it as the plan.
- Under 5 minutes to spare at the rail station: say so.
- The rail station is within walking reach ("no subway needed"): give the walk, then look up the rail train with `lirr` or `mnr`.
- No train does it: say so and give the walk all the way if one is listed. Do not make a way up.
- A feed failed: say which lines may be missing.

### Multi-leg trip planning

Plan trips across LIRR, Metro-North, and Subway connections. Uses `data/locations.json` for saved locations.

```bash
# Using saved locations
python3 scripts/mta.py trip --near-origin work --near-dest home --time 17:00

# Using coordinates
python3 scripts/mta.py trip --near-origin 40.75,-73.99 --near-dest 40.74,-73.68 --time 17:00

# Custom radius and count
python3 scripts/mta.py trip --near-origin work --near-dest home --time 17:00 --radius 2 --count 8
```

Trip planning finds commuter rail options from all systems and includes subway transfer legs where applicable (Penn Station, Grand Central, Atlantic Terminal, Jamaica, Woodside, Harlem-125 St).

### Find nearby stations (all systems)

```bash
python3 scripts/mta.py stations nearby --near home --radius 2
python3 scripts/mta.py stations nearby --lat 40.74 --lon -73.68
```

Returns LIRR, Metro-North, and Subway stations sorted by distance.

### Service alerts

```bash
python3 scripts/mta.py alerts                    # All systems
python3 scripts/mta.py alerts --system lirr       # LIRR only
python3 scripts/mta.py alerts --system mnr        # Metro-North only
python3 scripts/mta.py alerts --system subway     # Subway only
python3 scripts/mta.py alerts --json              # JSON output
```

### System-specific commands

```bash
python3 scripts/mta.py lirr --stations            # List all LIRR stations
python3 scripts/mta.py mnr --stations             # List all MNR stations
python3 scripts/mta.py lirr --routes              # List LIRR branches
python3 scripts/mta.py mnr --routes               # List MNR lines
python3 scripts/mta.py lirr --find-station "hyde"  # Search for a station
python3 scripts/mta.py lirr --alerts              # System-specific alerts
```

### Location management

Locations are stored in `data/locations.json`. Manage them conversationally:
- To add: geocode the user's address (via web search), then write to the JSON file directly
- To list: read and display the JSON file
- To update: modify the entry and rewrite the file

Format:
```json
{
  "home": {
    "address": "123 Main St, Anytown, NY 11000",
    "lat": 40.7432,
    "lon": -73.6812,
    "label": "Home"
  }
}
```

### Setup flow (first use)

When this skill is first activated and `data/locations.json` doesn't exist, ask the user:
1. "Where's home?" -- geocode the address via web search, save to locations.json
2. "Where's work?" -- same
3. "Any other places you travel to regularly?" -- save additional locations

After setup, when the user mentions a saved location, consider whether they might be asking about transit -- even without explicitly saying "train." For example, "how do I get home from the city" is a transit request if home is a saved location.

### Presenting trip results
- Highlight the best option (earliest arrival closest to target)
- Mention 2-3 alternatives with station distances
- For multi-leg trips, clearly show each leg (commuter rail + subway transfer)
- Note which branches/lines serve each option
- If there are relevant service alerts, check alerts and mention disruptions

### Following a train (track, delays, departure)

To follow one LIRR or Metro-North train until it leaves, use `scripts/watch_train.py`.
It reports each change: the track being posted (or changed), the delay changing by two
minutes or more, the train arriving, a cancellation, and its departure, which ends the
watch. It needs no setup: OpenClaw's scheduler runs it every 20 seconds and delivers
what it has to say to the chat, then the job removes itself.

```bash
python3 scripts/watch_train.py start --train 1582 --station NYK \
  --label "5:22 PM to Huntington" --arrives "6:14 PM" \
  --channel telegram --target <chat id> [--thread-id <topic id>]
python3 scripts/watch_train.py start --system mnr --train 873 --station GCT \
  --label "5:43 PM to White Plains" --channel telegram --target <chat id>
python3 scripts/watch_train.py status          # what is being followed, with track and delay
python3 scripts/watch_train.py stop            # everything, or --train 1582
```

- `--station` is the station the user is leaving from (its board is the one watched).
- `--label` is how the train is named in messages; use its departure time and destination.
- `--arrives` (optional) is its arrival time at the user's stop; it is added to the track message.
- `--channel`, `--target`, `--thread-id` say where to deliver: the channel, chat id and
  (for a forum topic) topic id of the conversation you are in. If you do not know the
  chat id, give only `--channel` and OpenClaw delivers to the most recent chat on it.
- `--until track` ends the watch once the track is posted, for someone who only wants that.

Workflow for "follow my train" / "tell me the track" / "remind me about train X":

1. Look up the train to confirm it exists and get its departure and arrival times. The
   train number is the third part of `trip_id` in the `--json` output
   (`GO203_26_1516` and `GO203_26_1516_1` are both train `1516`; do not take the last part).
2. Run `watch_train.py status --json`. If that train is already being followed, say so
   and give its track and delay; do not start it again.
3. Otherwise `watch_train.py start` as above.
4. Confirm in one sentence: the train, its expected track if `status` shows one, and
   that they will be told when the track posts or the delay changes.

For "are you watching my train?" or "what's the track?", use `status`. For "stop
following", use `stop`.

If the user has a `data/watch.json`, its commands receive every event instead of the
chat (see the README: it can drive a display or another service). Leave that file as it
is, and start the watch the same way; `--channel` and `--target` are then not needed.

#### Fallback: one-off track check with cron

If `watch_train.py start` answers with an error, use `scripts/check_track.py`, which
answers once: it prints a line when the track is assigned and exits non-zero until then.

```bash
openclaw cron add --every 20s \
  --command "cd skills/mta && python3 scripts/check_track.py --train 1582 --station NYK" \
  --channel telegram --delete-after-run \
  --name "Track watch: 5:22 PM to Huntington"

openclaw cron add --every 20s \
  --command "cd skills/mta && python3 scripts/check_track.py --system mnr --train 873 --station GCT" \
  --channel telegram --delete-after-run \
  --name "Track watch: 5:43 PM to White Plains"
```

**Note:** `check_track.py` and `watch_train.py` query undocumented endpoints used by the mylirr.org and mymnr.org web apps (`backend-unified.mylirr.org` / `backend-unified.mymnr.org`). These are not official public APIs and may change or become unavailable without notice. The rest of the skill uses the official MTA GTFS feeds and is not affected.

### Limitations
1. **Subway legs inside a trip are still estimates** -- `trip` gives a subway leg's frequency from schedule headways ("every ~8 min"). Live arrivals are per station (`subway`).
2. **No fares** -- cannot look up ticket prices.
3. **No bus** -- NJ Transit, MTA bus, and PATH are not included.

