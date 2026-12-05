#!/usr/bin/env python3
"""
NYC Commuter Transit Tool

Unified CLI for LIRR, Metro-North, and NYC Subway trip planning.

Usage:
    mta.py lirr "Penn Station" "New Hyde Park" --time 17:00
    mta.py mnr "Grand Central" "White Plains" --time 17:00
    mta.py subway "34 St-Penn Station" --lines A,C,E
    mta.py subway-to --from 40.7411,-73.9897
    mta.py subway-to "Atlantic Terminal" --from work
    mta.py trip --near-origin work --near-dest home --time 17:00
    mta.py stations nearby --near home
    mta.py alerts
    mta.py alerts --system lirr
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from gtfs import GtfsSystem, parse_gtfs_time, format_time, fuzzy_match_station

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent
DATA_DIR = SKILL_DIR / "data"
FEEDS_PATH = SCRIPTS_DIR / "feeds.json"


def _load_feeds():
    """Load feed configs from feeds.json."""
    if not FEEDS_PATH.exists():
        print(f"Error: missing config file {FEEDS_PATH}. "
              f"Reinstall the skill or check your install.", file=sys.stderr)
        sys.exit(1)
    try:
        with open(FEEDS_PATH) as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: {FEEDS_PATH} is not valid JSON: {e}", file=sys.stderr)
        sys.exit(1)


def _get_system(key):
    """Create a GtfsSystem for a given feed key."""
    feeds = _load_feeds()
    if key not in feeds:
        print(f"Error: unknown system '{key}'. Available: {', '.join(feeds.keys())}",
              file=sys.stderr)
        sys.exit(1)
    return GtfsSystem.from_config(key, feeds[key], DATA_DIR)


def _get_commuter_rail_systems():
    """Get all commuter rail GtfsSystems."""
    feeds = _load_feeds()
    systems = {}
    for key, config in feeds.items():
        if config.get("type") == "commuter_rail":
            systems[key] = GtfsSystem.from_config(key, config, DATA_DIR)
    return systems


def _handle_system_lookup(system_key, argv):
    """Handle: mta.py lirr|mnr "origin" "dest" [options]"""
    system = _get_system(system_key)

    parser = argparse.ArgumentParser(
        prog=f"mta.py {system_key}",
        description=f"Look up {system.name} train schedules."
    )
    parser.add_argument("origin", nargs="?", help="Origin station name or code")
    parser.add_argument("destination", nargs="?", help="Destination station name or code")
    parser.add_argument("--date", "-d", help="Date (YYYY-MM-DD, default: today)")
    parser.add_argument("--time", "-t", help="Time (HH:MM 24h, default: now)")
    parser.add_argument("--count", "-n", type=int, default=5, help="Number of results")
    parser.add_argument("--stations", action="store_true", help="List all stations")
    parser.add_argument("--routes", action="store_true", help="List all routes/branches")
    parser.add_argument("--alerts", action="store_true", help="Show service alerts")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--no-live", action="store_true", help="Skip real-time data")
    parser.add_argument("--find-station", help="Search for a station")

    args = parser.parse_args(argv)
    system.ensure_cache()

    if args.stations:
        stops = system.load_stops()
        stations = [(s["stop_name"], s.get("stop_code", ""), sid)
                     for sid, s in stops.items()]
        stations.sort()
        for name, code, sid in stations:
            print(f"  {code:<5} {name}")
        return

    if args.routes:
        routes = system.load_routes()
        for rid, r in routes.items():
            long_name = r.get("route_long_name", "")
            short_name = r.get("route_short_name", "")
            print(f"  {short_name:<10} {long_name}")
        return

    if args.alerts:
        alerts = system.fetch_alerts()
        if not alerts:
            print(f"No active {system.short_name} alerts.")
            return
        if args.json:
            print(json.dumps(alerts, indent=2))
            return
        print(f"{system.short_name} Service Alerts ({len(alerts)})\n")
        for i, a in enumerate(alerts, 1):
            print(f"{i}. {a['header']}")
            if a["description"]:
                desc = a["description"][:200]
                if len(a["description"]) > 200:
                    desc += "..."
                print(f"   {desc}")
            print()
        return

    if args.find_station:
        stops = system.load_stops()
        matches = fuzzy_match_station(args.find_station, stops)
        if args.json:
            print(json.dumps([
                {"stop_id": sid, "name": name,
                 "code": stops[sid].get("stop_code", ""), "score": score}
                for sid, name, score in matches[:10]
            ], indent=2))
            return
        if not matches:
            print(f"No stations matching '{args.find_station}'")
        else:
            for sid, name, score in matches[:10]:
                code = stops[sid].get("stop_code", "")
                print(f"  {code:<5} {name} (score: {score})")
        return

    if not args.origin or not args.destination:
        parser.print_help()
        return

    stops = system.load_stops()
    origin_matches = fuzzy_match_station(args.origin, stops)
    if not origin_matches:
        print(f"No station found matching '{args.origin}'.")
        return
    origin_id, origin_name, _ = origin_matches[0]

    dest_matches = fuzzy_match_station(args.destination, stops)
    if not dest_matches:
        print(f"No station found matching '{args.destination}'.")
        return
    dest_id, dest_name, _ = dest_matches[0]

    now = datetime.now()
    date_str = args.date or now.strftime("%Y-%m-%d")
    time_str = args.time or now.strftime("%H:%M")

    realtime = None
    if not args.no_live and date_str == now.strftime("%Y-%m-%d"):
        realtime = system.fetch_realtime()

    trains = system.find_trains(origin_id, dest_id, date_str, time_str,
                                args.count, realtime)

    if args.json:
        print(json.dumps(trains, indent=2))
        return

    if not trains:
        print(f"No {system.short_name} trains from {origin_name} to {dest_name} "
              f"at/after {format_time(parse_gtfs_time(time_str + ':00'))}")
        return

    day_name = datetime.strptime(date_str, "%Y-%m-%d").strftime("%A")
    print(f"{system.short_name} trains from {origin_name} to {dest_name}")
    print(f"{day_name} {date_str}, at/after {format_time(parse_gtfs_time(time_str + ':00'))}")
    if realtime is not None:
        print("(with real-time data)")
    print()

    print(f"{'Depart':<10} {'Arrive':<10} {'Duration':<10} {'Branch':<25} {'To'}")
    print("-" * 75)
    for t in trains:
        dur = f"{t['duration']}min"
        print(f"{t['depart_str']:<10} {t['arrive_str']:<10} {dur:<10} "
              f"{t['route']:<25} {t['headsign']}")


def _handle_subway(argv):
    """Handle: mta.py subway "station" [--lines A,C,E] [options]"""
    import subway_live

    parser = argparse.ArgumentParser(
        prog="mta.py subway",
        description="Live subway arrivals at a station."
    )
    parser.add_argument("station", help="Station name, or part of it")
    parser.add_argument("--lines", "-l", help="Only these lines, comma-separated (A,C,E)")
    parser.add_argument("--count", "-n", type=int, default=8, help="Number of trains")
    parser.add_argument("--within", "-w", type=int, default=30, help="Only trains due within this many minutes")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args(argv)

    lines = [line.strip() for line in args.lines.split(",") if line.strip()] if args.lines else None
    found = subway_live.station_arrivals(args.station, _get_system("subway"), lines=lines,
                                         count=args.count, within_min=args.within)
    if found["station"] is None:
        print(f"No subway station matches '{args.station}'.", file=sys.stderr)
        sys.exit(1)
    if args.json:
        print(json.dumps(found, indent=2))
        return
    subway_live.print_problems(found["problems"])
    print(f"{found['station']}: next trains")
    if not found["arrivals"]:
        print(f"  none due in the next {args.within} min")
    for arrival in found["arrivals"]:
        due = "now" if arrival["minutes"] == 0 else f"{arrival['minutes']} min"
        clock = datetime.fromtimestamp(arrival["time"]).strftime("%-I:%M %p")
        print(f"  {arrival['line']:<3} to {arrival['to']:<32} {due:>7}  ({clock})")


def _rail_station(name):
    """A rail station by name -> (its full name, lat, lon), or None. LIRR first, then Metro-North."""
    for key in ("lirr", "mnr"):
        system = _get_system(key)
        system.ensure_cache()
        stops = system.load_stops()
        matches = fuzzy_match_station(name, stops)
        if matches:
            stop = stops[matches[0][0]]
            return stop["stop_name"], float(stop["stop_lat"]), float(stop["stop_lon"])
    return None


def _rail_trains(station, home, after, max_changes=0, change_min=5, chances=False, count=12):
    """Rail rides from `station` to `home` leaving after a unix time, soonest first.

    One train, or with `max_changes` 1 two trains with a change between them (see
    rail_home). The timetable with live times, from the railroad that has both stations.
    A train after midnight may belong to the day before in the timetable (its 12:40 AM
    written 24:40), so the day before is looked at as well as the day itself.
    """
    from datetime import timedelta
    import rail_home
    from gtfs import MTA_TZ
    midnight = datetime.fromtimestamp(after, tz=MTA_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    for key in ("lirr", "mnr"):
        system = _get_system(key)
        system.ensure_cache()
        stops = system.load_stops()
        origin, dest = fuzzy_match_station(station, stops), fuzzy_match_station(home, stops)
        if not origin or not dest:
            continue
        realtime, trains = system.fetch_realtime(), {}
        for days_back in (1, 0):
            for trip_id, train in rail_home.timetable(system, midnight - timedelta(days=days_back), realtime).items():
                trains[(days_back, trip_id)] = train
        found = rail_home.rides(trains, origin[0][0], dest[0][0], after, max_changes=max_changes,
                                change_min=change_min, count=count, chances=chances)
        for ride in found:
            ride["to"] = stops[dest[0][0]]["stop_name"]
            if ride["changes"]:
                ride["change"]["at"] = stops[ride["change"]["at"]]["stop_name"]
        return found
    raise ValueError(f"no railroad has both '{station}' and '{home}'")


def _handle_subway_to(argv):
    """Handle: mta.py subway-to ["rail station"] --from <place or lat,lon> [options]"""
    import subway_way
    from locations import resolve_location

    parser = argparse.ArgumentParser(
        prog="mta.py subway-to",
        description="The subway from where you are to a rail station. Without a station, "
                    "the settings choose it (data/subway_settings.json)."
    )
    parser.add_argument("station", nargs="?", help="Rail station to head for (Penn Station, Atlantic Terminal, ...)")
    parser.add_argument("--from", dest="origin", required=True, help="Saved location name or lat,lon")
    parser.add_argument("--entered", help="The rail station you came into the city at today")
    parser.add_argument("--station-choice", choices=subway_way.STATION_CHOICES,
                        help="How the station is chosen when none is named")
    parser.add_argument("--preferred-station", help="The station 'preferred' means")
    parser.add_argument("--max-walk", type=float, dest="max_walk_miles", help="Longest walk to the subway, miles")
    parser.add_argument("--max-walk-out", type=float, dest="max_walk_out_miles",
                        help="Longest walk from the subway to the rail station, miles")
    parser.add_argument("--order", choices=subway_way.ORDERS, help="Which way comes first")
    parser.add_argument("--max-changes", type=int, dest="max_changes", choices=(0, 1),
                        help="The most changes of train in one way")
    parser.add_argument("--rail-changes", type=int, dest="rail_max_changes", choices=(0, 1),
                        help="The most changes of rail train on the ride home")
    parser.add_argument("--home", dest="home_station",
                        help="The rail station you ride home to: each way then names the train it makes")
    parser.add_argument("--within", type=int, dest="within_min", help="Only trains leaving within this many minutes")
    parser.add_argument("--count", "-n", type=int, default=5, help="Number of ways")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args(argv)

    overrides = {name: getattr(args, name) for name in
                 ("station_choice", "preferred_station", "max_walk_miles", "max_walk_out_miles", "order", "within_min", "home_station", "max_changes", "rail_max_changes")}
    try:
        lat, lon, _ = resolve_location(args.origin)
        found = subway_way.to_station(lat, lon, _get_system("subway"), _rail_station, asked=args.station,
                                      entered=args.entered, overrides=overrides, count=args.count,
                                      rail_trains=_rail_trains)
    except ValueError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    if args.json:
        print(json.dumps(found, indent=2))
        return
    import subway_live
    subway_live.print_problems(found["problems"])
    clock = lambda when: datetime.fromtimestamp(when).strftime("%-I:%M %p")
    print(f"To {' or '.join(found['stations'])} ({found['reason']})")
    settings = found["settings"]
    for station, minutes in found["on_foot"].items():
        if station in found["near"]:
            print(f"  {station} is about {minutes} min on foot: no subway needed")
        elif minutes <= settings["within_min"]:
            print(f"  on foot to {station}: about {minutes} min")
    if not found["ways"] and not found["near"]:
        print(f"  no train from within {settings['max_walk_miles']} mi of you to within "
              f"{settings['max_walk_out_miles']} mi of the station in the next {settings['within_min']} min, "
              f"with {'one change at most' if settings['max_changes'] else 'no change of train'}")
    for way in found["ways"]:
        change = way.get("change")
        middle = "" if not change else (
            f"change at {change['at']} {clock(change['arrives'])} to the {change['line']} toward {change['toward']}"
            + ("" if change["to"] == change["at"] else f" at {change['to']}")
            + f", leaves {clock(change['leaves'])} ({way['why']}), ")
        print(f"  {way['line']:<3} toward {way['toward']}, from {way['board']}: walk {way['walk_min']} min, "
              f"leaves {clock(way['leaves'])}, {middle}off at {way['off']} {clock(way['arrives'])}, "
              f"walk {way['walk_out_min']} min, at {way['station']} {clock(way['at_station'])}")
        if way.get("rail"):
            train = way["rail"]
            swap = train.get("change")
            via = "" if not swap else (f", change at {swap['at']} {clock(swap['arrives'])} "
                                       f"to the {clock(swap['leaves'])}")
            where = train["to"] if not swap else f"toward {train['toward']}"
            late = round((train.get("expected", train["leaves"]) - train["leaves"]) / 60)
            print(f"      makes the {clock(train['leaves'])} {where if swap else 'to ' + where}"
                  f"{f' (now {late} min late)' if late > 0 else ''}, "
                  f"{train['spare_min']} min to spare{via}, at {train['to']} {clock(train['arrives'])}")
        if way.get("rail_chance"):
            train = way["rail_chance"]
            swap = train.get("change")
            which = f"the {clock(swap['leaves'])} from {swap['at']}" if "change_if_late" in train else "it"
            via = "" if not swap else f", change at {swap['at']}"
            print(f"      a chance: the {clock(train['leaves'])}{via}, at {train['to']} {clock(train['arrives'])}, "
                  f"only if {which} stays late (now {train['late_min']} min late)")
        if "rail" in way and not way["rail"]:
            print(f"      no train to {settings['home_station']} found after it")


def _handle_subway_settings(argv):
    """Handle: mta.py subway-settings [--set name=value ...] [--unset name ...]"""
    import subway_way

    parser = argparse.ArgumentParser(
        prog="mta.py subway-settings",
        description="The settings of subway-to (data/subway_settings.json): show them, or change some. "
                    "Always prints JSON: every setting as it is, which are saved, the defaults and the choices."
    )
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="Set one (the value as JSON: 0.25, true, \"soonest\"; a bare word is taken as text)")
    parser.add_argument("--unset", action="append", default=[], metavar="NAME", help="Put one back to its default")
    args = parser.parse_args(argv)
    changes = {name: None for name in args.unset}
    for pair in args.set:
        name, _, value = pair.partition("=")
        try:
            changes[name] = json.loads(value)
        except ValueError:
            changes[name] = value
    try:
        settings = subway_way.change_settings(changes) if changes else subway_way.load_settings()
    except ValueError as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
    print(json.dumps({"settings": settings, "saved": subway_way.saved_settings(), "defaults": subway_way.SETTINGS,
                      "choices": {"station_choice": list(subway_way.STATION_CHOICES), "order": list(subway_way.ORDERS)}}))


def _handle_trip(argv):
    """Handle: mta.py trip --near-origin X --near-dest Y [options]"""
    from locations import resolve_location
    from trip import plan_multi_leg_trip

    parser = argparse.ArgumentParser(
        prog="mta.py trip",
        description="Plan a multi-leg commute across LIRR, Metro-North, and Subway."
    )
    parser.add_argument("--near-origin", required=True,
                        help="Origin: saved location name or lat,lon")
    parser.add_argument("--near-dest", required=True,
                        help="Destination: saved location name or lat,lon")
    parser.add_argument("--time", "-t", help="Depart at/after time (HH:MM 24h, default: now)")
    parser.add_argument("--date", "-d", help="Date (YYYY-MM-DD, default: today)")
    parser.add_argument("--radius", type=float, default=3.0,
                        help="Search radius in miles (default: 3)")
    parser.add_argument("--count", "-n", type=int, default=5, help="Max results (default: 5)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args(argv)

    origin_lat, origin_lon, origin_label = resolve_location(args.near_origin)
    dest_lat, dest_lon, dest_label = resolve_location(args.near_dest)

    now = datetime.now()
    date_str = args.date or now.strftime("%Y-%m-%d")
    time_str = args.time or now.strftime("%H:%M")

    systems = _get_commuter_rail_systems()

    journeys = plan_multi_leg_trip(
        origin_lat, origin_lon, dest_lat, dest_lon,
        date_str, time_str,
        radius_miles=args.radius, count=args.count,
        systems=systems,
    )

    if args.json:
        print(json.dumps(journeys, indent=2))
        return

    if not journeys:
        print(f"No transit options found from {origin_label} to {dest_label}")
        return

    print(f"Transit options from {origin_label} to {dest_label}")
    print(f"Departing after {format_time(parse_gtfs_time(time_str + ':00'))}\n")

    for i, j in enumerate(journeys, 1):
        total = j["total_duration_min"]
        print(f"Option {i} (~{total} min total):")
        for leg in j["legs"]:
            if leg["type"] == "commuter_rail":
                print(f"  {leg['depart_str']}  {leg['system']} {leg['from']} -> "
                      f"{leg['to']} ({leg['duration']}min, {leg['route']})")
            elif leg["type"] == "subway":
                lines_str = "/".join(leg.get("all_lines", [leg["line"]]))
                print(f"  {lines_str} train to {leg['to']} "
                      f"(~{leg['duration']}min, {leg['headway']})")
            elif leg["type"] == "walk":
                print(f"  {leg['description']}")
        print()


def _handle_stations_nearby(argv):
    """Handle: mta.py stations nearby --near X [options]"""
    from locations import resolve_location
    from geo import find_nearby_stations as find_nearby_rail
    from subway import find_nearby_subway_stations, build_station_lines

    parser = argparse.ArgumentParser(
        prog="mta.py stations nearby",
        description="Find transit stations near a location."
    )
    parser.add_argument("--near", help="Saved location name or lat,lon")
    parser.add_argument("--lat", type=float, help="Latitude")
    parser.add_argument("--lon", type=float, help="Longitude")
    parser.add_argument("--radius", type=float, default=3.0,
                        help="Search radius in miles (default: 3)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args(argv)

    if args.near:
        lat, lon, label = resolve_location(args.near)
    elif args.lat is not None and args.lon is not None:
        lat, lon, label = args.lat, args.lon, f"{args.lat},{args.lon}"
    else:
        print("Error: provide --near <location> or --lat/--lon", file=sys.stderr)
        sys.exit(1)

    all_results = []

    # Commuter rail stations
    systems = _get_commuter_rail_systems()
    for sys_key, system in systems.items():
        system.ensure_cache()
        stops = system.load_stops()
        nearby = find_nearby_rail(lat, lon, stops, radius_miles=args.radius)
        for r in nearby:
            r["system"] = system.short_name
        all_results.extend(nearby)

    # Subway stations (smaller radius — there are a lot of them)
    subway_radius = min(args.radius, 1.5)
    subway_stations = build_station_lines()
    subway_nearby = find_nearby_subway_stations(
        lat, lon, radius_miles=subway_radius, station_lines=subway_stations
    )
    for s in subway_nearby:
        all_results.append({
            "stop_id": s["stop_id"],
            "stop_name": s["name"],
            "distance_miles": s["distance_miles"],
            "system": "Subway",
            "lines": s["lines"],
        })

    all_results.sort(key=lambda r: r["distance_miles"])

    if args.json:
        print(json.dumps(all_results, indent=2, default=list))
        return

    if not all_results:
        print(f"No stations within {args.radius} mi of {label}")
        return

    print(f"Stations near {label} ({lat}, {lon}):\n")
    for r in all_results:
        system = r.get("system", "")
        lines = r.get("lines", [])
        lines_str = f"  ({', '.join(lines)})" if lines else ""
        print(f"  [{system:<6}] {r['stop_name']:<30} {r['distance_miles']:.1f} mi{lines_str}")


def _handle_alerts(argv):
    """Handle: mta.py alerts [--system X]"""
    parser = argparse.ArgumentParser(
        prog="mta.py alerts",
        description="Show MTA service alerts."
    )
    parser.add_argument("--system", "-s",
                        help="Filter by system (lirr, mnr, subway). Shows all if omitted.")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args(argv)

    feeds = _load_feeds()
    all_alerts = []

    for key, config in feeds.items():
        if args.system and key != args.system:
            continue
        system = GtfsSystem.from_config(key, config, DATA_DIR)
        alerts = system.fetch_alerts()
        for a in alerts:
            a["system"] = config["short_name"]
        all_alerts.extend(alerts)

    if args.json:
        print(json.dumps(all_alerts, indent=2))
        return

    if not all_alerts:
        label = f"{args.system}" if args.system else "MTA"
        print(f"No active {label} alerts.")
        return

    print(f"MTA Service Alerts ({len(all_alerts)})\n")
    for i, a in enumerate(all_alerts, 1):
        print(f"{i}. [{a['system']}] {a['header']}")
        if a["description"]:
            desc = a["description"][:200]
            if len(a["description"]) > 200:
                desc += "..."
            print(f"   {desc}")
        print()


def main():
    if len(sys.argv) < 2:
        print("Usage: mta.py <command> [options]")
        print()
        print("Commands:")
        print("  lirr <origin> <dest>     LIRR schedule lookup")
        print("  mnr <origin> <dest>      Metro-North schedule lookup")
        print("  subway <station>         Live subway arrivals at a station")
        print("  subway-to --from X       The subway from a position to a rail station")
        print("  subway-settings          Show or change the settings of subway-to")
        print("  trip --near-origin X     Multi-leg trip planner")
        print("  stations nearby --near X Find nearby stations (all systems)")
        print("  alerts                   Service alerts (all systems)")
        return

    cmd = sys.argv[1]

    if cmd in ("lirr", "mnr"):
        _handle_system_lookup(cmd, sys.argv[2:])
    elif cmd == "subway":
        _handle_subway(sys.argv[2:])
    elif cmd == "subway-to":
        _handle_subway_to(sys.argv[2:])
    elif cmd == "subway-settings":
        _handle_subway_settings(sys.argv[2:])
    elif cmd == "trip":
        _handle_trip(sys.argv[2:])
    elif cmd == "stations":
        if len(sys.argv) > 2 and sys.argv[2] == "nearby":
            _handle_stations_nearby(sys.argv[3:])
        else:
            print("Usage: mta.py stations nearby --near <location>")
    elif cmd == "alerts":
        _handle_alerts(sys.argv[2:])
    else:
        print(f"Unknown command: {cmd}")
        print("Available: lirr, mnr, subway, subway-to, subway-settings, trip, stations, alerts")
        sys.exit(1)


if __name__ == "__main__":
    main()
