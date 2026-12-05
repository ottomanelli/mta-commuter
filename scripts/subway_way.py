"""The subway to a rail station from where you are.

Given a position and a rail station (Penn Station, Atlantic Terminal, ...), finds the
subway stations within walking reach, and among the trains now running the ones that
stop there after you can walk to them and then stop at a subway station within walking
reach of the rail station. Each is a "way": walk, the train, the walk out, when you are
there. No station is listed by hand at either end: both are found by distance, so a
train that stops a few streets from the rail station counts as well as one under it.

A way is one train, or two with one change between them. Where trains can be changed,
and the least time a change takes, come from the MTA's timetable (transfers.txt). A way
with a change is only offered when a rule in the settings says so: see offered_changes.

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

# The ways of choosing which rail station to head for.
STATION_CHOICES = ("preferred", "entered", "soonest")

SETTINGS = {
    # The rail station to head for, by its name on the railroad.
    "preferred_station": "Penn Station",
    # "preferred": always the preferred station. "entered": the one you came into the
    # city at, when the caller says which. "soonest": whichever of city_stations a
    # subway gets you to first.
    "station_choice": "preferred",
    # The rail stations "soonest" chooses among.
    "city_stations": ["Penn Station", "Atlantic Terminal"],
    # The longest walk to a subway station, in a straight line.
    "max_walk_miles": 0.5,
    # The longest walk from the subway to the rail station, in a straight line.
    "max_walk_out_miles": 0.5,
    # Streets are not straight lines: the walk is this many times the straight line.
    "walk_detour": 1.3,
    "walk_mph": 3.0,
    # From the street to the platform edge.
    "platform_min": 1,
    # Trains that leave later than this are not offered.
    "within_min": 30,
    # "soonest": by when you are at the rail station. "least_walk": the least walking first
    # (both walks counted; see same_walk_min).
    # "rail_train": by the rail ride home each way makes, the one home first first; among
    # the ways that make the same ride, the least walking first. Needs home_station.
    "order": "soonest",
    # Where the rail train is taken to. With it set, each way names the train it makes.
    "home_station": None,
    # Walks within this many minutes of the least are the same kind of walk: among
    # them the way that is at the rail station first comes first.
    "same_walk_min": 5,
    # The most changes of train in one way: 0 (one train only) or 1.
    "max_changes": 1,
    # Offer a way with a change when the single trains all need more walking than this
    # many minutes (both walks counted) and the change needs less. None: never for this.
    "change_if_walk_over_min": 15,
    # Offer a way with a change when it makes an earlier rail train than any single
    # train does. Has a say only when home_station is set.
    "change_for_earlier_rail": True,
    # Offer ways with a change when no single train does it.
    "change_if_no_single_train": True,
    # Minutes added to the least time the timetable gives for a change. The timetable
    # gives none at all for some stations, and a change in no time is not one to count on.
    "change_spare_min": 2,
    # The most changes of rail train on the ride home: 0 (a train straight to the home
    # station only) or 1 (a change at any station both trains stop at, Jamaica say).
    "rail_max_changes": 1,
    # A ride home with a change is named in place of a straight train only when it is
    # home at least this many minutes sooner.
    "rail_change_saves_min": 10,
    # A rail train listed late may make the time up, so rides are planned on timetable
    # times. True: a ride that only works if a train stays late is still mentioned, as a
    # chance beside the ride planned on, when it would be home sooner. False: never.
    "rail_late_chances": True,
    # Minutes a change of rail train needs.
    "rail_change_min": 5,
    # Minutes needed at the rail station before a train can be made.
    "rail_spare_min": 2,
}
ORDERS = ("soonest", "least_walk", "rail_train")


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
    if settings["max_changes"] not in (0, 1):
        raise ValueError("max_changes must be 0 or 1: a way with two changes is not built")
    if settings["rail_max_changes"] not in (0, 1):
        raise ValueError("rail_max_changes must be 0 or 1: a ride home with two changes is not built")
    if settings["order"] == "rail_train" and not settings["home_station"]:
        raise ValueError("order 'rail_train' needs home_station: which train a way makes depends on where it goes")
    return settings


def saved_settings(path=None):
    """What the settings file holds: only the settings someone changed."""
    path = SETTINGS_PATH if path is None else path
    if not Path(path).exists():
        return {}
    with open(path) as f:
        return json.load(f)


def change_settings(changes, path=None):
    """Change settings in the file and return all of them as they then are.

    `changes` is {name: value}; a value of None takes the setting out of the file, back
    to its default. Nothing is written unless the whole result is one load_settings takes.
    """
    path = SETTINGS_PATH if path is None else path
    saved = saved_settings(path)
    for name, value in changes.items():
        if name not in SETTINGS:
            raise ValueError(f"unknown subway setting: {name}")
        if value is None:
            saved.pop(name, None)
        else:
            if type(value) is not type(SETTINGS[name]) and not (
                    isinstance(value, (int, float)) and isinstance(SETTINGS[name], (int, float))
                    and not isinstance(value, bool) and not isinstance(SETTINGS[name], bool)
            ) and SETTINGS[name] is not None:
                raise ValueError(f"{name} must be like {json.dumps(SETTINGS[name])}")
            saved[name] = value
    checked = dict(SETTINGS)
    checked.update(saved)
    for name, choices in (("station_choice", STATION_CHOICES), ("order", ORDERS)):
        if checked[name] not in choices:
            raise ValueError(f"{name} must be one of: {', '.join(choices)}")
    if checked["max_changes"] not in (0, 1) or checked["rail_max_changes"] not in (0, 1):
        raise ValueError("max_changes and rail_max_changes must be 0 or 1")
    if checked["order"] == "rail_train" and not checked["home_station"]:
        raise ValueError("order 'rail_train' needs home_station")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(str(path) + ".tmp")
    temporary.write_text(json.dumps(saved, indent=2) + "\n")
    temporary.replace(path)
    return load_settings(path=path)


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


def reach(lat, lon, stops, rail_at, settings):
    """What is in walking reach -> (miles all the way, boardable, ends).

    `boardable` is {station: miles from you}; `ends` is {station: minutes from its train
    to the rail station}: up from the platform, then the walk.
    """
    all_the_way = haversine_miles(lat, lon, rail_at[0], rail_at[1])
    boardable = stations_within(lat, lon, stops, settings["max_walk_miles"])
    ends = {station: walk_minutes(miles, settings) + settings["platform_min"]
            for station, miles in stations_within(rail_at[0], rail_at[1], stops, settings["max_walk_out_miles"]).items()}
    return all_the_way, boardable, ends


def boards_of(trip, boardable, settings, now):
    """Where you can catch this train -> [(walk minutes, place in the trip, station, time), ...]."""
    boards = []
    for at, stop in enumerate(trip["stops"]):
        station, _ = subway_live.platform(stop["stop_id"])
        if station in boardable:
            on_foot = walk_minutes(boardable[station], settings)
            ready = now + (on_foot + settings["platform_min"]) * 60
            if ready <= stop["time"] <= now + settings["within_min"] * 60:
                boards.append((on_foot, at, station, stop["time"]))
    return boards


def offs_of(trip, ends):
    """Where this train leaves you in reach of the rail station ->
    [(when you are at the rail station, place in the trip, station, time), ...]."""
    offs = []
    for at, stop in enumerate(trip["stops"]):
        station, _ = subway_live.platform(stop["stop_id"])
        if station in ends:
            offs.append((stop["time"] + ends[station] * 60, at, station, stop["time"]))
    return offs


def ways(trips, lat, lon, stops, rail_name, rail_at, settings, now=None, line_names=None):
    """Every single train that gets you from (lat, lon) to the rail station at `rail_at`.

    `rail_at` is the rail station's (lat, lon). Returns (ways, on_foot, near): `on_foot`
    is the minutes to walk all the way to the rail station. `near` is true when that is
    within the longest walk to a subway; then no train is offered and `ways` is empty.
    A train passing several stations in reach of you is boarded at the one nearest you,
    and left at whichever station in reach of the rail station puts you there first.
    A way: {"station", "changes": 0, "line", "toward", "board", "board_id", "board_at"
    (where that station is: lat, lon), "walk_min",
    "leaves", "off", "off_id", "arrives", "walk_out_min", "at_station", "ride_min"};
    times are unix times, "at_station" is when you are at the rail station itself.
    """
    now = time.time() if now is None else now
    line_names = line_names or {}
    all_the_way_miles, boardable, ends = reach(lat, lon, stops, rail_at, settings)
    all_the_way = round(walk_minutes(all_the_way_miles, settings))
    if all_the_way_miles <= settings["max_walk_miles"]:
        return [], all_the_way, True

    found = []
    for trip in trips:
        boards = boards_of(trip, boardable, settings, now)
        if not boards:
            continue
        first = min(board[1] for board in boards)
        offs = [off for off in offs_of(trip, ends) if off[1] > first]
        if not offs:
            continue
        at_station, off_at, off_id, arrives = min(offs)
        on_foot, _, board_id, leaves = min(board for board in boards if board[1] < off_at)
        found.append({
            "station": rail_name, "changes": 0, "line": line_names.get(trip["route"]) or trip["route"],
            "toward": subway_live.stop_name(trip["stops"][-1]["stop_id"], stops),
            "board": subway_live.stop_name(board_id, stops), "board_id": board_id,
            "board_at": [float(stops[board_id]["stop_lat"]), float(stops[board_id]["stop_lon"])],
            "walk_min": round(on_foot), "leaves": leaves,
            "off": subway_live.stop_name(off_id, stops), "off_id": off_id, "arrives": arrives,
            "walk_out_min": round(ends[off_id]), "at_station": at_station,
            "ride_min": round((arrives - leaves) / 60),
        })
    return found, all_the_way, False


def change_ways(trips, lat, lon, stops, rail_name, rail_at, changes, settings, now=None, line_names=None):
    """Every way with one change of train from (lat, lon) to the rail station at `rail_at`.

    `changes` is {station: [(station to change to, least seconds), ...]}, the timetable's
    own list. The first train is caught as in `ways`; it is left at a station the list
    allows a change at, and the second train is the one from there that puts you at the
    rail station first, leaving no sooner than the change takes. A change at a station
    you could have walked to is not offered: that second train is a single train.
    Of several first trains that make the same second train, only the last to leave is kept.
    A way is as in `ways`, with "changes": 1 and "change": {"at", "arrives", "to", "line",
    "toward", "leaves", "wait_min"}: where the first train is left and when, the station
    the second is caught at, and the minutes between.
    """
    now = time.time() if now is None else now
    line_names = line_names or {}
    all_the_way_miles, boardable, ends = reach(lat, lon, stops, rail_at, settings)
    if all_the_way_miles <= settings["max_walk_miles"]:
        return []

    # For each train: the best place to leave it after each stop, and where it stops.
    best_off, stops_at = [], {}
    for number, trip in enumerate(trips):
        after, best = [None] * len(trip["stops"]), None
        offs = {off[1]: off for off in offs_of(trip, ends)}
        for at in range(len(trip["stops"]) - 1, -1, -1):
            after[at] = best
            if at in offs and (best is None or offs[at] < best):
                best = offs[at]
        best_off.append(after)
        for at, stop in enumerate(trip["stops"]):
            station, way = subway_live.platform(stop["stop_id"])
            stops_at.setdefault(station, []).append((number, at, stop["time"], way))

    by_second = {}
    for number, trip in enumerate(trips):
        boards = boards_of(trip, boardable, settings, now)
        if not boards:
            continue
        first = min(board[1] for board in boards)
        for at in range(first + 1, len(trip["stops"])):
            stop = trip["stops"][at]
            station, way = subway_live.platform(stop["stop_id"])
            if station in boardable:
                continue
            for other, seconds in changes.get(station, []):
                ready = stop["time"] + seconds + settings["change_spare_min"] * 60
                for second, second_at, leaves_again, second_way in stops_at.get(other, []):
                    if second == number or leaves_again < ready or best_off[second][second_at] is None:
                        continue
                    if trips[second]["route"] == trip["route"] and second_way == way:
                        continue                      # the same line the same way: no change, a later train
                    at_station, _, off_id, arrives = best_off[second][second_at]
                    on_foot, _, board_id, leaves = min(board for board in boards if board[1] < at)
                    kept = by_second.get(second)
                    # The last first train to leave; of its changes, the one with the longer wait.
                    if kept and (kept["leaves"], kept["change"]["leaves"] - kept["change"]["arrives"]) >= (
                            leaves, leaves_again - stop["time"]):
                        continue
                    by_second[second] = {
                        "station": rail_name, "changes": 1,
                        "line": line_names.get(trip["route"]) or trip["route"],
                        "toward": subway_live.stop_name(trip["stops"][-1]["stop_id"], stops),
                        "board": subway_live.stop_name(board_id, stops), "board_id": board_id,
                        "board_at": [float(stops[board_id]["stop_lat"]), float(stops[board_id]["stop_lon"])],
                        "walk_min": round(on_foot), "leaves": leaves,
                        "change": {
                            "at": subway_live.stop_name(station, stops), "arrives": stop["time"],
                            "to": subway_live.stop_name(other, stops),
                            "line": line_names.get(trips[second]["route"]) or trips[second]["route"],
                            "toward": subway_live.stop_name(trips[second]["stops"][-1]["stop_id"], stops),
                            "leaves": leaves_again, "wait_min": int((leaves_again - stop["time"]) // 60),
                        },
                        "off": subway_live.stop_name(off_id, stops), "off_id": off_id, "arrives": arrives,
                        "walk_out_min": round(ends[off_id]), "at_station": at_station,
                        "ride_min": round((arrives - leaves) / 60),
                    }
    return list(by_second.values())


def offered_changes(single, changed, settings):
    """Which ways with a change are offered beside the single trains, and why.

    The rules, each a setting: when no single train does it (change_if_no_single_train);
    when a change makes an earlier rail train than any single train (change_for_earlier_rail,
    which needs the rail trains looked up); when every single train needs more walking
    than change_if_walk_over_min and the change needs less, by more than same_walk_min.
    Each way offered gets "why".
    """
    if not single:
        if not settings["change_if_no_single_train"]:
            return []
        return [{**way, "why": "no single train does it"} for way in changed]
    offered = []
    least = min(total_walk(way) for way in single)
    earliest = min((way["rail"]["arrives"] for way in single if way.get("rail")), default=float("inf"))
    limit = settings["change_if_walk_over_min"]
    for way in changed:
        if settings["change_for_earlier_rail"] and way.get("rail") and way["rail"]["arrives"] < earliest:
            offered.append({**way, "why": "home sooner"})
        elif limit is not None and least > limit and total_walk(way) + settings["same_walk_min"] < least:
            offered.append({**way, "why": "less walking"})
    return offered


def with_rail_trains(found, trains, settings):
    """Give each way the rail ride it makes, of those leaving once you are at the station:
    the straight train that is home first, or a ride with a change when that is home
    sooner by rail_change_saves_min or more, or when there is no straight train.

    `trains` is {rail station: [{"leaves", "arrives", "changes", ...}, ...]}, unix times.
    A way gets "rail": that ride with "spare_min", the minutes at the station before it
    leaves; or None when none of the rides looked up can be made. With rail_late_chances
    it also gets "rail_chance": a ride home sooner that only works if a train stays as
    late as it is listed ("late_min"), or None. The order never goes by a chance.
    """
    for way in found:
        ready = way["at_station"] + settings["rail_spare_min"] * 60
        rides = trains.get(way["station"], [])
        makes = [train for train in rides if train["leaves"] >= ready and "change_if_late" not in train]
        home = lambda train: train["arrives"]
        straight = min((train for train in makes if not train.get("changes")), key=home, default=None)
        changing = min((train for train in makes if train.get("changes")), key=home, default=None)
        made = straight
        if changing and (straight is None or
                         changing["arrives"] <= straight["arrives"] - settings["rail_change_saves_min"] * 60):
            made = changing
        spare = lambda train: int((train["leaves"] - way["at_station"]) // 60)
        way["rail"] = made and {**made, "spare_min": spare(made)}
        if not settings["rail_late_chances"]:
            continue
        # A ride that needs a train to stay late: the one boarded here, or the one changed to.
        chances = [train for train in rides if train not in makes and train.get("expected", train["leaves"]) >= ready
                   and (made is None or train["arrives"] < made["arrives"])]
        chance = min(chances, key=home, default=None)
        way["rail_chance"] = chance and {
            **chance, "spare_min": spare(chance),
            "late_min": chance.get("change_if_late", round((chance.get("expected", chance["leaves"]) - chance["leaves"]) / 60))}
    return found


def total_walk(way):
    return way["walk_min"] + way.get("walk_out_min", 0)


def by_kind_of_walk(found, settings):
    """Order ways by walking, counting walks within same_walk_min of each other as the same.

    The least walk and every walk within same_walk_min of it are one kind; the least of
    what is left starts the next kind. Within a kind, first at the rail station first.
    """
    ordered, kind, least = [], [], None
    for way in sorted(found, key=total_walk):
        if least is not None and total_walk(way) > least + settings["same_walk_min"]:
            ordered.extend(sorted(kind, key=lambda way: way["at_station"]))
            kind, least = [], None
        least = total_walk(way) if least is None else least
        kind.append(way)
    return ordered + sorted(kind, key=lambda way: way["at_station"])


def in_order(found, settings):
    if settings["order"] == "least_walk":
        return by_kind_of_walk(found, settings)
    if settings["order"] == "rail_train":
        # By when the ride made is home; a way that makes none comes after every way that makes one.
        homes = {}
        for way in found:
            homes.setdefault(way["rail"]["arrives"] if way.get("rail") else float("inf"), []).append(way)
        return [way for home in sorted(homes) for way in by_kind_of_walk(homes[home], settings)]
    return sorted(found, key=lambda way: way["at_station"])


def to_station(lat, lon, subway, rail, asked=None, entered=None, overrides=None, count=5, now=None, fetch=None,
               rail_trains=None):
    """The subway from (lat, lon) to the rail station the settings choose.

    `rail` finds a rail station by name -> (its full name, lat, lon), or None.
    `rail_trains(station, home, after, max_changes, change_min, chances)` lists the rail rides from a
    station to the home station leaving after a unix time; it is asked when home_station is set.
    Returns {"stations", "reason", "ways", "on_foot": {station: minutes to walk all the
    way}, "near": [stations within the longest walk, no train needed], "settings", "problems"}.
    """
    settings = load_settings(overrides)
    asked_names, reason = pick_station(settings, asked=asked, entered=entered)
    places = {}
    for name in asked_names:
        place = rail(name)
        if place is None:
            raise ValueError(f"'{name}' is not a rail station the skill knows")
        places[place[0]] = (place[1], place[2])
    now = time.time() if now is None else now
    subway.ensure_cache()
    stops = subway.load_stops()
    trips, problems = subway_live.fetch_trips(now=now, fetch=fetch)
    line_names = subway_live.line_names_from(subway.load_routes())
    changes = subway.load_transfers() if settings["max_changes"] else {}
    single, changed, walks, near = [], [], {}, []
    for name, rail_at in places.items():
        some, on_foot, close = ways(trips, lat, lon, stops, name, rail_at, settings,
                                    now=now, line_names=line_names)
        single.extend(some)
        walks[name] = on_foot
        if close:
            near.append(name)
        elif changes:
            changed.extend(change_ways(trips, lat, lon, stops, name, rail_at, changes, settings,
                                       now=now, line_names=line_names))
    if settings["home_station"]:
        if rail_trains is None:
            raise ValueError("home_station is set but there is no way to look up rail trains")
        firsts = {}
        for way in single + changed:
            firsts[way["station"]] = min(firsts.get(way["station"], way["at_station"]), way["at_station"])
        with_rail_trains(single + changed, {name: rail_trains(name, settings["home_station"], first,
                                                              settings["rail_max_changes"], settings["rail_change_min"],
                                                              settings["rail_late_chances"])
                                            for name, first in firsts.items()}, settings)
    found = list(single)
    for name in places:
        found.extend(offered_changes([way for way in single if way["station"] == name],
                                     [way for way in changed if way["station"] == name], settings))
    return {
        "stations": list(places), "reason": reason, "ways": in_order(found, settings)[:count],
        "on_foot": walks, "near": near, "settings": settings, "problems": problems,
    }
