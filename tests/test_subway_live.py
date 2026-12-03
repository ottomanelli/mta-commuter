"""Live subway arrivals, from made-up feeds: nothing here reaches the network."""
import sys
from pathlib import Path

from google.transit import gtfs_realtime_pb2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import subway_live
from subway_live import arrivals, fetch_trips, platform, read_feed, stations_named

NOW = 1_800_000_000


def feed(trips, written=NOW):
    """Feed bytes. `trips` is [(trip_id, route, [(stop_id, minutes from NOW), ...]), ...]."""
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "1.0"
    message.header.timestamp = written
    for number, (trip_id, route, stops) in enumerate(trips):
        entity = message.entity.add()
        entity.id = str(number)
        entity.trip_update.trip.trip_id = trip_id
        entity.trip_update.trip.route_id = route
        for stop_id, minutes in stops:
            update = entity.trip_update.stop_time_update.add()
            update.stop_id = stop_id
            update.arrival.time = NOW + round(minutes * 60)
    return message.SerializeToString()


def trips_of(*trips):
    return read_feed(feed(list(trips)))[0]


STOPS = {
    "A28": {"stop_id": "A28", "stop_name": "34 St-Penn Station", "location_type": "1"},
    "A28N": {"stop_id": "A28N", "stop_name": "34 St-Penn Station", "location_type": "", "parent_station": "A28"},
    "128": {"stop_id": "128", "stop_name": "34 St-Penn Station", "location_type": "1"},
    "D17": {"stop_id": "D17", "stop_name": "34 St-Herald Sq", "location_type": "1"},
    "A02": {"stop_id": "A02", "stop_name": "Inwood-207 St", "location_type": "1"},
}


class TestReadFeed:
    def test_a_trip_keeps_its_stops_in_order_with_times(self):
        trips, written = read_feed(feed([("t1", "A", [("A30N", 1), ("A28N", 3)])]))
        assert written == NOW
        assert trips == [{"trip_id": "t1", "route": "A", "stops": [
            {"stop_id": "A30N", "time": NOW + 60}, {"stop_id": "A28N", "time": NOW + 180}]}]

    def test_a_trip_with_no_times_is_left_out(self):
        message = gtfs_realtime_pb2.FeedMessage()
        message.header.gtfs_realtime_version = "1.0"
        message.entity.add(id="1").trip_update.trip.trip_id = "empty"
        assert read_feed(message.SerializeToString())[0] == []


class TestPlatform:
    def test_a_platform_is_its_station_and_a_direction(self):
        assert platform("A28N") == ("A28", "N")
        assert platform("128S") == ("128", "S")

    def test_a_station_has_no_direction(self):
        assert platform("A28") == ("A28", None)


class TestArrivals:
    def test_soonest_first_with_where_each_train_ends(self):
        trips = trips_of(("late", "C", [("A28N", 9), ("A02N", 40)]),
                         ("soon", "A", [("A28N", 2), ("A02N", 30)]))
        found = arrivals(trips, ["A28"], now=NOW)
        assert [(a["line"], a["minutes"], a["direction"], a["last_stop_id"]) for a in found] == [
            ("A", 2, "N", "A02N"), ("C", 9, "N", "A02N")]

    def test_only_the_lines_asked_for(self):
        trips = trips_of(("a", "A", [("A28N", 2), ("A02N", 30)]), ("c", "C", [("A28N", 4), ("A02N", 30)]))
        assert [a["line"] for a in arrivals(trips, ["A28"], now=NOW, lines=["c"])] == ["C"]

    def test_lines_are_named_as_riders_name_them(self):
        trips = trips_of(("s", "GS", [("901N", 2), ("902N", 4)]))
        found = arrivals(trips, ["901"], now=NOW, lines=["S"], line_names={"GS": "S"})
        assert [a["line"] for a in found] == ["S"]

    def test_a_train_that_has_gone_and_one_too_far_off_are_left_out(self):
        trips = trips_of(("gone", "A", [("A28N", -2), ("A02N", 30)]),
                         ("far", "A", [("A28N", 45), ("A02N", 70)]),
                         ("due", "A", [("A28N", -0.2), ("A02N", 30)]))
        assert [a["trip_id"] for a in arrivals(trips, ["A28"], now=NOW, within_min=30)] == ["due"]

    def test_a_train_ending_here_is_not_an_arrival(self):
        trips = trips_of(("ends", "A", [("A30N", 1), ("A28N", 3)]))
        assert arrivals(trips, ["A28"], now=NOW) == []

    def test_several_stations_of_one_name_are_looked_at_together(self):
        trips = trips_of(("a", "A", [("A28N", 5), ("A02N", 30)]), ("one", "1", [("128S", 2), ("142S", 30)]))
        assert [(a["line"], a["station_id"]) for a in arrivals(trips, ["A28", "128"], now=NOW)] == [
            ("1", "128"), ("A", "A28")]


class TestFetchTrips:
    def test_a_feed_that_fails_is_named_and_the_others_are_kept(self):
        def fetch(url):
            if url.endswith("bad"):
                raise OSError("no route to host")
            return feed([("t1", "A", [("A28N", 2), ("A02N", 30)])])

        trips, problems = fetch_trips(urls=["x%2Fgtfs-ace", "x%2Fbad"], fetch=fetch, now=NOW)
        assert [trip["trip_id"] for trip in trips] == ["t1"]
        assert len(problems) == 1 and problems[0].startswith("bad: could not be read")

    def test_a_feed_that_stopped_updating_is_left_out_and_named(self):
        old = feed([("t1", "L", [("L01N", 2), ("L02N", 4)])], written=NOW - 600)
        trips, problems = fetch_trips(urls=["x%2Fgtfs-l"], fetch=lambda url: old, now=NOW)
        assert trips == []
        assert problems == ["gtfs-l: last updated 10 min ago, left out"]

    def test_bytes_that_are_not_a_feed_are_a_problem_not_a_crash(self):
        trips, problems = fetch_trips(urls=["x%2Fgtfs-g"], fetch=lambda url: b"<html>busy</html>", now=NOW)
        assert trips == [] and len(problems) == 1


class TestStationsNamed:
    def test_every_station_of_that_name(self):
        assert sorted(stations_named("34 St-Penn Station", STOPS)) == [
            ("128", "34 St-Penn Station"), ("A28", "34 St-Penn Station")]

    def test_part_of_a_name_and_not_a_platform(self):
        assert stations_named("herald", STOPS) == [("D17", "34 St-Herald Sq")]

    def test_no_match(self):
        assert stations_named("zzz", STOPS) == []


class TestFeedList:
    def test_the_feed_list_names_live_subway_feeds(self):
        urls = subway_live.feed_urls()
        assert len(urls) >= 8 and all(url.startswith("https://") for url in urls)
        assert subway_live.feed_name(urls[1]) == "gtfs-ace"


class TestStationArrivals:
    class Subway:
        def ensure_cache(self): pass
        def load_stops(self): return STOPS
        def load_routes(self): return {"A": {"route_short_name": "A"}}

    def test_ready_to_print_with_the_last_stop_by_name(self, monkeypatch):
        monkeypatch.setattr(subway_live, "feed_urls", lambda: ["x%2Fgtfs-ace"])
        found = subway_live.station_arrivals(
            "penn", self.Subway(), now=NOW, fetch=lambda url: feed([("t1", "A", [("A28N", 3), ("A02N", 30)])]))
        assert found["station"] == "34 St-Penn Station"
        assert sorted(found["station_ids"]) == ["128", "A28"]
        assert found["arrivals"] == [{"line": "A", "to": "Inwood-207 St", "minutes": 3, "time": NOW + 180, "direction": "N"}]
        assert found["problems"] == []

    def test_no_station_of_that_name_asks_no_feed(self):
        def fetch(url):
            raise AssertionError("no feed should be asked")
        assert subway_live.station_arrivals("zzz", self.Subway(), now=NOW, fetch=fetch)["station"] is None
