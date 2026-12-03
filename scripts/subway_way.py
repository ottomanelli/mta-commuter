"""The subway to a rail station from where you are.

Given a position and a rail station (Penn Station, Atlantic Terminal, ...), finds the
subway stations within walking reach, and among the trains now running the ones that
stop there after you can walk to them and then stop at the rail station's own subway
station. Each is a "way": walk, the train, when it gets there.

Only one train per way: a way that changes trains is not built. When no single train
does it, the answer says so.

Every choice is a setting (see SETTINGS), read from data/subway_settings.json and
overridden per call. Which rail station to head for is one of them: see pick_station.
"""

import json
import time
from pathlib import Path

import subway_live
from geo import haversine_miles


SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPTS_DIR.parent / "data"
SETTINGS_PATH = DATA_DIR / "subway_settings.json"
TRANSFERS_PATH = SCRIPTS_DIR / "transfers.json"

# The ways of choosing which rail station to head for.
STATION_CHOICES = ("preferred", "entered", "soonest")

SETTINGS = {
    # The rail station to head for, by its name in transfers.json.
    "preferred_station": "Penn Station",
    # "preferred": always the preferred station. "entered": the one you came into the
    # city at, when the caller says which. "soonest": whichever of city_stations a
    # subway gets you to first.
    "station_choice": "preferred",
    # The rail stations "soonest" chooses among.
    "city_stations": ["Penn Station", "Atlantic Terminal"],
    # The longest walk to a subway station, in a straight line.
    "max_walk_miles": 0.5,
    # Streets are not straight lines: the walk is this many times the straight line.
    "walk_detour": 1.3,
    "walk_mph": 3.0,
    # From the street to the platform edge.
    "platform_min": 1,
    # Trains that leave later than this are not offered.
    "within_min": 30,
    # "soonest": by when you are at the rail station. "least_walk": the shortest walk first.
    "order": "soonest",
}
ORDERS = ("soonest", "least_walk")


def load_settings(overrides=None, path=None):
    """The settings: the defaults, then the settings file, then `overrides`.

    A name the skill does not know, or a choice it does not offer, is an error and not
    quietly dropped: a setting that does nothing is worse than one that is refused.
    """
    settings = dict(SETTINGS)
    path = SETTINGS_PATH if path is None else path
    saved = {}
    if Path(path).exists():
        with open(path) as f:
            saved = json.load(f)
    for source in (saved, {k: v for k, v in (overrides or {}).items() if v is not None}):
        unknown = sorted(set(source) - set(SETTINGS))
        if unknown:
            raise ValueError(f"unknown subway setting: {', '.join(unknown)}")
        settings.update(source)
    if settings["station_choice"] not in STATION_CHOICES:
        raise ValueError(f"station_choice must be one of: {', '.join(STATION_CHOICES)}")
    if settings["order"] not in ORDERS:
        raise ValueError(f"order must be one of: {', '.join(ORDERS)}")
    return settings


def load_rail_stations(path=None):
    """Rail station name -> its subway stations, from transfers.json."""
    with open(TRANSFERS_PATH if path is None else path) as f:
        return json.load(f)


def pick_station(settings, asked=None, entered=None):
    """Which rail station(s) to head for, and why -> (names, reason).

    `asked` is a station named in the request ("to Penn Station"): it always wins.
    `entered` is the station the caller says you came into the city at today.
    With station_choice "entered" and no `entered`, the preferred station is used and
    the reason says that, so the answer never passes it off as the entered one.
    """
    if asked:
        return [asked], "asked for"
    choice = settings["station_choice"]
    if choice == "soonest":
        return list(settings["city_stations"]), "whichever is reached first"
    if choice == "entered":
        if entered:
            return [entered], "where you came into the city"
        return [settings["preferred_station"]], "your preferred station; where you came in is not known"
    return [settings["preferred_station"]], "your preferred station"


def walk_minutes(miles, settings):
    return miles * settings["walk_detour"] / settings["walk_mph"] * 60


def stations_within(lat, lon, stops, max_miles):
    """Subway stations (not platforms) within `max_miles` -> {station id: miles}."""
    near = {}
    for stop_id, stop in stops.items():
        if stop.get("location_type") != "1":
            continue
        miles = haversine_miles(lat, lon, float(stop["stop_lat"]), float(stop["stop_lon"]))
        if miles <= max_miles:
            near[stop_id] = miles
    return near


def rail_subway_stations(rail_name, rail_stations, stops):
    """A rail station's subway stations -> {station id: [(lines, walk_min), ...]}.

    transfers.json names them ("34 St-Penn Station") with the lines and the walk from
    the platform to the rail station; the timetable gives the ids of that name.
    """
    entries = rail_stations[rail_name]["subway_stations"]
    found = {}
    for stop_id, stop in stops.items():
        if stop.get("location_type") != "1":
            continue
        mine = [(set(e["lines"]), e["walk_min"]) for e in entries if e["name"] == stop["stop_name"]]
        if mine:
            found[stop_id] = mine
    return found


def walk_from_platform(line, entries):
    """Minutes from a line's platform to the rail station; None if the line is not listed there."""
    for lines, walk_min in entries:
        if line in lines:
            return walk_min
    return None


def ways(trips, lat, lon, stops, rail_name, rail_stations, settings, now=None, line_names=None):
    """Every single train that gets you from (lat, lon) to `rail_name`.

    Returns (ways, on_foot, near): `on_foot` is the minutes to walk all the way to the
    rail station's nearest subway station. `near` is true when that is within the
    longest walk; then no train is offered and `ways` is empty.
    A train passing several stations in reach is boarded at the one nearest you.
    A way: {"station", "line", "toward", "board", "board_id", "walk_min", "leaves",
    "arrives", "at_station", "ride_min"}; times are unix times, "at_station" is when
    you are at the rail station itself.
    """
    now = time.time() if now is None else now
    line_names = line_names or {}
    near = stations_within(lat, lon, stops, settings["max_walk_miles"])
    ends = rail_subway_stations(rail_name, rail_stations, stops)

    all_the_way = round(min(
        walk_minutes(haversine_miles(lat, lon, float(stops[sid]["stop_lat"]), float(stops[sid]["stop_lon"])), settings)
        for sid in ends))
    if any(sid in ends for sid in near):
        return [], all_the_way, True
    boardable = near

    found = []
    for trip in trips:
        line = line_names.get(trip["route"]) or trip["route"]
        boards = []                                  # every station in reach this train can be caught at
        for stop in trip["stops"]:
            station, _ = subway_live.platform(stop["stop_id"])
            if station in boardable:
                on_foot = walk_minutes(boardable[station], settings)
                ready = now + (on_foot + settings["platform_min"]) * 60
                if ready <= stop["time"] <= now + settings["within_min"] * 60:
                    boards.append((on_foot, station, stop["time"]))
                continue
            if not boards or station not in ends:
                continue
            out = walk_from_platform(line, ends[station])
            if out is None:
                continue
            on_foot, station_id, leaves = min(boards)
            found.append({
                "station": rail_name, "line": line,
                "toward": subway_live.stop_name(trip["stops"][-1]["stop_id"], stops),
                "board": subway_live.stop_name(station_id, stops), "board_id": station_id,
                "walk_min": round(on_foot), "leaves": leaves, "arrives": stop["time"],
                "at_station": stop["time"] + out * 60,
                "ride_min": round((stop["time"] - leaves) / 60),
            })
            break
    return found, all_the_way, False


def in_order(found, settings):
    if settings["order"] == "least_walk":
        return sorted(found, key=lambda way: (way["walk_min"], way["at_station"]))
    return sorted(found, key=lambda way: way["at_station"])


def to_station(lat, lon, subway, asked=None, entered=None, overrides=None, count=5, now=None, fetch=None):
    """The subway from (lat, lon) to the rail station the settings choose.

    Returns {"stations", "reason", "ways", "on_foot": {station: minutes to walk all the
    way}, "near": [stations within the longest walk, no train needed], "settings", "problems"}.
    """
    settings = load_settings(overrides)
    rail_stations = load_rail_stations()
    names, reason = pick_station(settings, asked=asked, entered=entered)
    for name in names:
        if name not in rail_stations:
            raise ValueError(f"'{name}' is not a rail station the skill knows: {', '.join(rail_stations)}")
    now = time.time() if now is None else now
    subway.ensure_cache()
    stops = subway.load_stops()
    trips, problems = subway_live.fetch_trips(now=now, fetch=fetch)
    line_names = subway_live.line_names_from(subway.load_routes())
    found, walks, near = [], {}, []
    for name in names:
        some, on_foot, close = ways(trips, lat, lon, stops, name, rail_stations, settings,
                                    now=now, line_names=line_names)
        found.extend(some)
        walks[name] = on_foot
        if close:
            near.append(name)
    return {
        "stations": names, "reason": reason, "ways": in_order(found, settings)[:count],
        "on_foot": walks, "near": near, "settings": settings, "problems": problems,
    }
