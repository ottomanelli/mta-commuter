"""The rail ride home from a station: one train, or two with one change between them.

A ride that changes trains (at Jamaica, say) is found from the timetable alone: any
station where a train from the first station stops and a train to the home station
stops later is a place to change. None is listed by hand.

Times are unix times throughout. Live times, where the railroad gives them, are laid
over the timetable, and they are trusted in one direction only. A train you are on
that runs late gets you there later: that is counted, so a late first train does not
make a connection it would miss. A train you mean to board that runs late may make up
the time, and a train does not leave before its timetable time: so boarding is planned
on the timetable time, and a ride that only works if a train stays late is a "chance",
given apart and only when asked for.
"""

from bisect import bisect_left
from datetime import timedelta

from gtfs import parse_gtfs_time


HALF_A_DAY = 12 * 60 * 60


def timetable(system, day, realtime=None):
    """Every train running on `day` (a datetime at that day's midnight).

    Returns {trip id: {"branch", "toward", "stops": [(stop id, arrives, leaves, expected), ...]}}
    with the stops in order: `arrives` is the live arrival where there is one, `leaves`
    the time to plan boarding on (the timetable's, or the live one if that is sooner),
    `expected` the live departure.
    """
    services = system.load_active_services(day.strftime("%Y-%m-%d"))
    trips, routes = system.load_trips(), system.load_routes()
    start = day.timestamp()
    running = {}
    for row in system.load_stop_times():
        trip = trips.get(row["trip_id"])
        if not trip or trip["service_id"] not in services:
            continue
        live = (realtime or {}).get(row["trip_id"], {}).get(row["stop_id"], {})
        timetabled = start + parse_gtfs_time(row["departure_time"]) * 60
        arrives = start + parse_gtfs_time(row["arrival_time"]) * 60
        expected = timetabled
        # The same train runs under the same name every day; a live time belongs to the
        # day it is near, not to the same train the day before or after.
        if live.get("arr") and abs(live["arr"] - arrives) < HALF_A_DAY:
            arrives = live["arr"]
        if live.get("dep") and abs(live["dep"] - timetabled) < HALF_A_DAY:
            expected = live["dep"]
        running.setdefault(row["trip_id"], []).append(
            (int(row["stop_sequence"]), row["stop_id"], arrives, min(timetabled, expected), expected))
    found = {}
    for trip_id, stops in running.items():
        route = routes.get(trips[trip_id].get("route_id", ""), {})
        found[trip_id] = {
            "branch": route.get("route_long_name", route.get("route_short_name", "?")),
            "toward": trips[trip_id].get("trip_headsign", ""),
            "stops": [stop[1:] for stop in sorted(stops)],
        }
    return found


def rides(trains, origin, dest, after, max_changes=1, change_min=5, within_min=360, count=12, chances=False):
    """The rides from `origin` to `dest` leaving at or after `after`, soonest first.

    A ride: {"leaves", "expected", "arrives", "changes": 0 or 1, "branch", "toward"} and,
    with a change, "change": {"at": stop id, "arrives", "leaves", "expected", "branch",
    "toward"}: where the first train is left, when, and the train taken from there.
    "leaves" is the time to plan on and "expected" the live one (see the top of this file).
    A change needs `change_min` minutes before the second train's "leaves".
    With `chances`, a first train counts if it is expected at or after `after` though
    its timetable time is before (the caller tells those apart by "leaves"), and a change
    that only works if the second train stays late is given too, marked
    "change_if_late": the minutes late it is now.
    Only first trains leaving within `within_min` are looked at. A ride is left out when
    another of its kind leaves no sooner, is home no later, and has no more changes.
    At most `count` rides to plan on are given, and as many chances beside them.
    """
    firsts, seconds = [], {}                 # trains from the origin; trains to the dest, by where they stop before it
    for trip_id, train in trains.items():
        places = {stop[0]: at for at, stop in enumerate(train["stops"])}
        if origin in places:
            at = places[origin]
            _, _, leaves, expected = train["stops"][at]
            if after <= (expected if chances else leaves) and leaves <= after + within_min * 60:
                firsts.append((trip_id, at))
        if dest in places:
            home = train["stops"][places[dest]][1]
            for stop_id, _, leaves, expected in train["stops"][:places[dest]]:
                seconds.setdefault(stop_id, []).append((leaves, expected, home, trip_id))

    def changing(train, at, late):
        """The best ride that leaves this train for another; `late` counts on expected times."""
        best = None
        for stop_id, arrives, _, _ in train["stops"][at + 1:]:
            if stop_id == dest:
                break
            for leaves_again, expected, home, second in seconds.get(stop_id, []):
                ready = arrives + change_min * 60
                if trains[second] is train or (expected if late else leaves_again) < ready:
                    continue
                if late and leaves_again >= ready:
                    continue                          # it works on the timetable: not a chance
                if best is None or home < best["arrives"]:
                    best = {"leaves": train["stops"][at][2], "expected": train["stops"][at][3],
                            "arrives": home, "changes": 1, "branch": train["branch"], "toward": train["toward"],
                            "change": {"at": stop_id, "arrives": arrives, "leaves": leaves_again, "expected": expected,
                                       "branch": trains[second]["branch"], "toward": trains[second]["toward"]}}
                    if late:
                        best["change_if_late"] = round((expected - leaves_again) / 60)
        return best

    found, maybe = [], []
    for trip_id, at in firsts:
        train = trains[trip_id]
        for stop_id, arrives, _, _ in train["stops"][at + 1:]:
            if stop_id == dest:
                found.append({"leaves": train["stops"][at][2], "expected": train["stops"][at][3], "arrives": arrives,
                              "changes": 0, "branch": train["branch"], "toward": train["toward"]})
                break
        if max_changes:
            found.extend(filter(None, [changing(train, at, late=False)]))
            if chances:
                maybe.extend(filter(None, [changing(train, at, late=True)]))

    def kept(some):
        def beaten(ride):
            mine = (ride["expected"], ride["arrives"], ride["changes"])
            return any(other is not ride and other["expected"] >= ride["expected"]
                       and other["arrives"] <= ride["arrives"] and other["changes"] <= ride["changes"]
                       and (other["expected"], other["arrives"], other["changes"]) != mine for other in some)
        return [ride for ride in some if not beaten(ride)]

    soonest = lambda some: sorted(kept(some), key=lambda ride: (ride["leaves"], ride["arrives"]))[:count]
    return sorted(soonest(found) + soonest(maybe), key=lambda ride: (ride["leaves"], ride["arrives"]))
