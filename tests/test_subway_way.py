"""The subway to a rail station from a position, from made-up feeds and stations."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import subway_way
from subway_way import SETTINGS, load_settings, pick_station, ways
from .test_subway_live import NOW, feed
from subway_live import read_feed

# A made-up line running south down one avenue: North St, Mid St, then the rail station.
STOPS = {
    "N1": {"stop_name": "North St", "location_type": "1", "stop_lat": "40.7500", "stop_lon": "-73.9900"},
    "M1": {"stop_name": "Mid St", "location_type": "1", "stop_lat": "40.7450", "stop_lon": "-73.9900"},
    "R1": {"stop_name": "Rail St", "location_type": "1", "stop_lat": "40.7300", "stop_lon": "-73.9900"},
    "E1": {"stop_name": "End St", "location_type": "1", "stop_lat": "40.7000", "stop_lon": "-73.9900"},
    "M1S": {"stop_name": "Mid St", "location_type": "", "parent_station": "M1",
            "stop_lat": "40.7450", "stop_lon": "-73.9900"},
}
RAIL = {"Rail Terminal": {"subway_stations": [{"name": "Rail St", "lines": ["X"], "walk_min": 4}]},
        "Other Terminal": {"subway_stations": [{"name": "End St", "lines": ["X"], "walk_min": 2}]}}
AT_MID = (40.7450, -73.9900)          # standing on top of Mid St


def trips_of(*trips):
    return read_feed(feed(list(trips)))[0]


def found(trips, where=AT_MID, rail="Rail Terminal", **changed):
    return ways(trips, where[0], where[1], STOPS, rail, RAIL, {**SETTINGS, **changed}, now=NOW)


class TestWays:
    def test_a_train_from_a_station_in_reach_to_the_rail_station(self):
        some, on_foot, _ = found(trips_of(("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])))
        assert on_foot == 27                                      # a mile and a bit, all the way on foot
        assert [(w["line"], w["board"], w["toward"], w["walk_min"], w["ride_min"]) for w in some] == [
            ("X", "Mid St", "End St", 0, 6)]
        assert some[0]["leaves"] == NOW + 300
        assert some[0]["at_station"] == NOW + (11 + 4) * 60      # the walk out of the subway is counted

    def test_a_train_you_cannot_walk_to_in_time_is_left_out(self):
        some, _, _ = found(trips_of(("t", "X", [("M1S", 0.5), ("R1S", 6), ("E1S", 20)])))
        assert some == []                                         # a minute is needed to reach the platform

    def test_a_train_running_the_other_way_is_left_out(self):
        some, _, _ = found(trips_of(("t", "X", [("R1N", 2), ("M1N", 8), ("N1N", 12)])))
        assert some == []

    def test_a_line_not_listed_at_the_rail_station_is_left_out(self):
        some, _, _ = found(trips_of(("t", "Y", [("M1S", 5), ("R1S", 11), ("E1S", 20)])))
        assert some == []

    def test_a_station_beyond_the_longest_walk_is_not_used(self):
        far = (40.7450, -73.9700)                                 # about a mile east
        trips = trips_of(("t", "X", [("M1S", 35), ("R1S", 39), ("E1S", 50)]))
        assert found(trips, where=far)[0] == []
        assert len(found(trips, where=far, max_walk_miles=1.2, within_min=60)[0]) == 1

    def test_a_train_leaving_too_far_off_is_left_out(self):
        some, _, _ = found(trips_of(("t", "X", [("M1S", 45), ("R1S", 50), ("E1S", 60)])))
        assert some == []

    def test_a_train_is_boarded_at_the_station_nearest_you(self):
        between = (40.7460, -73.9900)                             # North St and Mid St both in reach, Mid nearer
        some, _, _ = found(trips_of(("t", "X", [("N1S", 12), ("M1S", 14), ("R1S", 20), ("E1S", 30)])), where=between)
        assert [(w["board"], w["leaves"]) for w in some] == [("Mid St", NOW + 14 * 60)]

    def test_at_the_rail_station_already_it_is_a_walk(self):
        some, walk, near = found(trips_of(("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])), where=(40.7300, -73.9900))
        assert walk == 0 and near and some == []


class TestOrder:
    WAYS = [{"walk_min": 6, "at_station": 100}, {"walk_min": 2, "at_station": 300}]

    def test_soonest_at_the_station_first(self):
        assert subway_way.in_order(self.WAYS, {"order": "soonest"})[0]["at_station"] == 100

    def test_least_walk_first(self):
        assert subway_way.in_order(self.WAYS, {"order": "least_walk"})[0]["walk_min"] == 2


class TestPickStation:
    def test_the_preferred_station_unless_told_otherwise(self):
        assert pick_station(SETTINGS) == (["Penn Station"], "your preferred station")

    def test_a_station_asked_for_always_wins(self):
        settings = {**SETTINGS, "station_choice": "entered"}
        assert pick_station(settings, asked="Atlantic Terminal", entered="Penn Station")[0] == ["Atlantic Terminal"]

    def test_where_you_came_into_the_city(self):
        settings = {**SETTINGS, "station_choice": "entered"}
        assert pick_station(settings, entered="Atlantic Terminal") == (
            ["Atlantic Terminal"], "where you came into the city")

    def test_entered_but_not_known_says_so(self):
        names, reason = pick_station({**SETTINGS, "station_choice": "entered"})
        assert names == ["Penn Station"] and "not known" in reason

    def test_soonest_looks_at_every_city_station(self):
        assert pick_station({**SETTINGS, "station_choice": "soonest"})[0] == ["Penn Station", "Atlantic Terminal"]


class TestSettings:
    def test_the_file_changes_the_defaults_and_a_call_changes_the_file(self, tmp_path):
        path = tmp_path / "s.json"
        path.write_text(json.dumps({"max_walk_miles": 0.3, "order": "least_walk"}))
        settings = load_settings({"order": "soonest", "within_min": None}, path=path)
        assert (settings["max_walk_miles"], settings["order"], settings["within_min"]) == (0.3, "soonest", 30)

    def test_no_file_is_the_defaults(self, tmp_path):
        assert load_settings(path=tmp_path / "none.json") == SETTINGS

    def test_an_unknown_setting_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="unknown subway setting: walk_speed"):
            load_settings({"walk_speed": 4}, path=tmp_path / "none.json")

    def test_a_choice_not_offered_is_refused(self, tmp_path):
        with pytest.raises(ValueError, match="station_choice"):
            load_settings({"station_choice": "nearest"}, path=tmp_path / "none.json")

    def test_the_example_file_is_the_defaults(self):
        example = Path(subway_way.DATA_DIR) / "subway_settings.json.example"
        assert json.loads(example.read_text()) == SETTINGS


class TestToStation:
    class Subway:
        def ensure_cache(self): pass
        def load_stops(self): return STOPS
        def load_routes(self): return {"X": {"route_short_name": "X"}}

    def run(self, monkeypatch, tmp_path, **kwargs):
        monkeypatch.setattr(subway_way, "load_rail_stations", lambda: RAIL)
        monkeypatch.setattr(subway_way, "SETTINGS_PATH", tmp_path / "none.json")
        monkeypatch.setattr(subway_way.subway_live, "feed_urls", lambda: ["x%2Fgtfs-x"])
        data = feed([("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])])
        return subway_way.to_station(*AT_MID, self.Subway(), now=NOW, fetch=lambda url: data, **kwargs)

    def test_soonest_of_two_stations(self, monkeypatch, tmp_path):
        answer = self.run(monkeypatch, tmp_path, overrides={
            "station_choice": "soonest", "city_stations": ["Rail Terminal", "Other Terminal"]})
        assert [w["station"] for w in answer["ways"]] == ["Rail Terminal", "Other Terminal"]
        assert answer["problems"] == []

    def test_a_station_the_skill_does_not_know_is_an_error(self, monkeypatch, tmp_path):
        with pytest.raises(ValueError, match="not a rail station"):
            self.run(monkeypatch, tmp_path, asked="Nowhere")
