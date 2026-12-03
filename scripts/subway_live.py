"""Live NYC Subway arrivals.

Reads the MTA's GTFS-realtime subway feeds (no key needed): every train now running,
with the time it is expected at each stop still ahead of it. From that, the next
trains at a station, by line and by where each one ends.

The feeds are listed in feeds.json under subway -> gtfs_rt_urls. Each covers a group
of lines; all are asked at once. A feed that cannot be fetched, or whose data is old,
is left out and named in `problems`: its lines are then missing, not guessed.

Station names and line names come from the static GTFS feed (see subway.py).
"""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen

from google.transit import gtfs_realtime_pb2

from gtfs import fuzzy_match_station


SCRIPTS_DIR = Path(__file__).resolve().parent
FEEDS_PATH = SCRIPTS_DIR / "feeds.json"

FETCH_TIMEOUT_SEC = 10
# The MTA rewrites each feed every few seconds. One older than this has stopped being
# updated, and its times are no longer to be believed.
STALE_AFTER_SEC = 120
# A train due this long ago may still be at the platform.
JUST_LEFT_SEC = 30
# A platform's stop id is its station's id and the direction the train runs.
DIRECTIONS = ("N", "S")


def feed_urls():
    """The live subway feeds, from feeds.json."""
    with open(FEEDS_PATH) as f:
        feeds = json.load(f)
    urls = feeds.get("subway", {}).get("gtfs_rt_urls")
    if not urls:
        raise KeyError("feeds.json has no subway -> gtfs_rt_urls")
    return urls


def feed_name(url):
    """'.../nyct%2Fgtfs-ace' -> 'gtfs-ace', for naming a feed in a problem."""
    return url.rsplit("%2F", 1)[-1].rsplit("/", 1)[-1]


def read_feed(data):
    """One feed's bytes -> (trips, when the feed was written, as a unix time).

    A trip is {"trip_id", "route", "stops": [{"stop_id", "time"}, ...]}: the stops still
    ahead of the train, in order, each with the unix time it is expected there.
    """
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(data)
    trips = []
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        stops = []
        for stop in update.stop_time_update:
            when = stop.arrival.time or stop.departure.time
            if when:
                stops.append({"stop_id": stop.stop_id, "time": when})
        if stops:
            trips.append({"trip_id": update.trip.trip_id, "route": update.trip.route_id, "stops": stops})
    return trips, feed.header.timestamp


def _fetch(url):
    return urlopen(url, timeout=FETCH_TIMEOUT_SEC).read()


def fetch_trips(urls=None, fetch=None, now=None):
    """Every running train from every feed -> (trips, problems).

    `problems` names each feed that could not be used and why. `fetch` takes a url and
    returns bytes (for tests).
    """
    urls = feed_urls() if urls is None else urls
    fetch = fetch or _fetch
    now = time.time() if now is None else now

    def one(url):
        try:
            return read_feed(fetch(url))
        except Exception as error:               # the network, or bytes that are not a feed
            return error

    with ThreadPoolExecutor(max_workers=max(1, len(urls))) as pool:
        results = list(pool.map(one, urls))

    trips, problems = [], []
    for url, result in zip(urls, results):
        if isinstance(result, Exception):
            problems.append(f"{feed_name(url)}: could not be read ({result})")
            continue
        found, written = result
        age = now - written
        if age > STALE_AFTER_SEC:
            problems.append(f"{feed_name(url)}: last updated {round(age / 60)} min ago, left out")
            continue
        trips.extend(found)
    return trips, problems


def platform(stop_id):
    """'A28N' -> ('A28', 'N'). A stop id with no direction -> (stop_id, None)."""
    if len(stop_id) > 1 and stop_id[-1] in DIRECTIONS:
        return stop_id[:-1], stop_id[-1]
    return stop_id, None


def arrivals(trips, station_ids, now=None, lines=None, within_min=30, line_names=None):
    """The trains still to come at any of `station_ids`, soonest first.

    `lines` keeps only those lines (by the name riders use: "A", "S"). `line_names` maps
    a feed's route id to that name where they differ ("GS" -> "S").
    Each: {"line", "station_id", "direction", "time", "minutes", "last_stop_id", "trip_id"}.
    `last_stop_id` is the platform where the train ends, which says which way it runs.
    """
    now = time.time() if now is None else now
    station_ids = set(station_ids)
    line_names = line_names or {}
    wanted = {line.upper() for line in lines} if lines else None
    found = []
    for trip in trips:
        line = line_names.get(trip["route"]) or trip["route"]
        if wanted is not None and line.upper() not in wanted:
            continue
        for stop in trip["stops"]:
            station, direction = platform(stop["stop_id"])
            if station not in station_ids:
                continue
            wait = stop["time"] - now
            if wait < -JUST_LEFT_SEC or wait > within_min * 60:
                break
            # A train is not "arriving" where it ends.
            if stop is trip["stops"][-1]:
                break
            found.append({
                "line": line, "station_id": station, "direction": direction,
                "time": stop["time"], "minutes": max(0, round(wait / 60)),
                "last_stop_id": trip["stops"][-1]["stop_id"], "trip_id": trip["trip_id"],
            })
            break
    found.sort(key=lambda arrival: arrival["time"])
    return found


def stations_named(query, stops):
    """The stations a name means -> [(stop_id, name), ...].

    Several stations can share a name where lines cross ("34 St-Penn Station" is one
    station on the A/C/E and another on the 1/2/3): all with the best-matching name are
    returned. Only stations are looked at, not their platforms.
    """
    stations = {sid: stop for sid, stop in stops.items() if stop.get("location_type") == "1"}
    matches = fuzzy_match_station(query, stations)
    if not matches:
        return []
    _, best_name, best_score = matches[0]
    return [(sid, name) for sid, name, score in matches if score == best_score and name == best_name]


def stop_name(stop_id, stops):
    """The name of a platform or station; the id itself if the timetable has none."""
    stop = stops.get(stop_id) or stops.get(platform(stop_id)[0])
    return stop["stop_name"] if stop else stop_id


def line_names_from(routes):
    """Route id -> the name riders use, from the static feed's routes ("GS" -> "S")."""
    return {route_id: route.get("route_short_name") or route_id for route_id, route in routes.items()}


def station_arrivals(query, subway, lines=None, count=8, within_min=30, now=None, fetch=None):
    """The next trains at the station(s) `query` names, ready to print or send.

    Returns {"station", "station_ids", "arrivals": [{"line", "to", "minutes", "time",
    "direction"}], "problems"}; "station" is None when no station matches.
    """
    subway.ensure_cache()
    stops = subway.load_stops()
    named = stations_named(query, stops)
    if not named:
        return {"station": None, "station_ids": [], "arrivals": [], "problems": []}
    trips, problems = fetch_trips(now=now, fetch=fetch)
    coming = arrivals(trips, [sid for sid, _ in named], now=now, lines=lines,
                      within_min=within_min, line_names=line_names_from(subway.load_routes()))
    return {
        "station": named[0][1],
        "station_ids": [sid for sid, _ in named],
        "arrivals": [{
            "line": arrival["line"], "to": stop_name(arrival["last_stop_id"], stops),
            "minutes": arrival["minutes"], "time": arrival["time"], "direction": arrival["direction"],
        } for arrival in coming[:count]],
        "problems": problems,
    }


def print_problems(problems):
    for problem in problems:
        print(f"Warning: {problem}", file=sys.stderr)
