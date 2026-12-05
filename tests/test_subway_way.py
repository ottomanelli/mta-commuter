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
# Rail stations by where they are: Rail Terminal is on top of Rail St, Other Terminal on End St.
RAIL = {"Rail Terminal": (40.7300, -73.9900), "Other Terminal": (40.7000, -73.9900)}
SIDE = (40.7300, -73.9870)            # a rail station three streets east of Rail St: about 0.16 mi
AT_MID = (40.7450, -73.9900)          # standing on top of Mid St


def trips_of(*trips):
    return read_feed(feed(list(trips)))[0]


def found(trips, where=AT_MID, rail="Rail Terminal", rail_at=None, **changed):
    return ways(trips, where[0], where[1], STOPS, rail, rail_at or RAIL[rail], {**SETTINGS, **changed}, now=NOW)


class TestWays:
    def test_a_train_from_a_station_in_reach_to_the_rail_station(self):
        some, on_foot, _ = found(trips_of(("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])))
        assert on_foot == 27                                      # a mile and a bit, all the way on foot
        assert [(w["line"], w["board"], w["toward"], w["walk_min"], w["ride_min"]) for w in some] == [
            ("X", "Mid St", "End St", 0, 6)]
        assert some[0]["leaves"] == NOW + 300
        assert (some[0]["off"], some[0]["walk_out_min"]) == ("Rail St", 1)
        assert some[0]["board_at"] == [40.745, -73.99]
        assert some[0]["at_station"] == NOW + (11 + 1) * 60      # up from the platform is counted

    def test_a_train_you_cannot_walk_to_in_time_is_left_out(self):
        some, _, _ = found(trips_of(("t", "X", [("M1S", 0.5), ("R1S", 6), ("E1S", 20)])))
        assert some == []                                         # a minute is needed to reach the platform

    def test_a_train_running_the_other_way_is_left_out(self):
        some, _, _ = found(trips_of(("t", "X", [("R1N", 2), ("M1N", 8), ("N1N", 12)])))
        assert some == []

    def test_a_station_a_few_streets_from_the_rail_station_counts(self):
        some, _, _ = found(trips_of(("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])), rail_at=SIDE)
        assert [(w["off"], w["walk_out_min"]) for w in some] == [("Rail St", 5)]
        assert some[0]["at_station"] == pytest.approx(NOW + (11 + 5.1) * 60, abs=10)   # the walk out is counted

    def test_a_station_beyond_the_longest_walk_out_does_not_count(self):
        trips = trips_of(("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)]))
        assert found(trips, rail_at=SIDE, max_walk_out_miles=0.1)[0] == []

    def test_a_train_is_left_where_you_are_at_the_rail_station_first(self):
        stops = {**STOPS, "Q1": {"stop_name": "Near St", "location_type": "1",
                                 "stop_lat": "40.7340", "stop_lon": "-73.9900"}}      # 0.28 mi before Rail St
        trips = trips_of(("t", "X", [("M1S", 5), ("Q1S", 10), ("R1S", 11), ("E1S", 20)]))
        some, _, _ = ways(trips, *AT_MID, stops, "Rail Terminal", RAIL["Rail Terminal"], dict(SETTINGS), now=NOW)
        assert [w["off"] for w in some] == ["Rail St"]            # a minute more on the train beats eight on foot

    def test_a_station_in_reach_of_both_you_and_the_rail_station_can_be_boarded(self):
        trips = trips_of(("t", "X", [("N1S", 12), ("M1S", 14), ("R1S", 20), ("E1S", 30)]))
        some, _, _ = found(trips, where=(40.7460, -73.9900), max_walk_out_miles=1.2)   # Mid St is in reach of both
        assert [(w["board"], w["off"]) for w in some] == [("Mid St", "Rail St")]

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
    WAYS = [{"walk_min": 9, "at_station": 100}, {"walk_min": 2, "at_station": 300}]

    def test_soonest_at_the_station_first(self):
        assert subway_way.in_order(self.WAYS, {"order": "soonest"})[0]["at_station"] == 100

    def test_least_walk_first(self):
        assert subway_way.in_order(self.WAYS, {"order": "least_walk", "same_walk_min": 5})[0]["walk_min"] == 2


# A second made-up line, Y, crossing the first at Cross St and ending under the rail station.
CROSS = {
    **STOPS,
    "C1": {"stop_name": "Cross St", "location_type": "1", "stop_lat": "40.7350", "stop_lon": "-73.9900"},
    "C2": {"stop_name": "Cross St Lower", "location_type": "1", "stop_lat": "40.7350", "stop_lon": "-73.9905"},
    "U1": {"stop_name": "Under Rail", "location_type": "1", "stop_lat": "40.7300", "stop_lon": "-73.9600"},
}
FAR_RAIL = (40.7300, -73.9600)        # a rail station the X does not go near
CHANGES = {"C1": [("C1", 120), ("C2", 180)]}


class TestChangeWays:
    def changed(self, *trips, changes=CHANGES, **settings):
        return subway_way.change_ways(trips_of(*trips), *AT_MID, CROSS, "Far Terminal", FAR_RAIL, changes,
                                      {**SETTINGS, "change_spare_min": 0, **settings}, now=NOW)

    X = ("x", "X", [("M1S", 5), ("C1S", 8), ("E1S", 20)])

    def test_one_change_where_the_timetable_allows_it(self):
        (way,) = self.changed(self.X, ("y", "Y", [("C1N", 11), ("U1N", 18)]))
        assert (way["changes"], way["line"], way["board"], way["leaves"]) == (1, "X", "Mid St", NOW + 300)
        assert way["change"] == {"at": "Cross St", "arrives": NOW + 480, "to": "Cross St", "line": "Y",
                                 "toward": "Under Rail", "leaves": NOW + 660, "wait_min": 3}
        assert (way["off"], way["at_station"]) == ("Under Rail", NOW + (18 + 1) * 60)

    def test_a_second_train_leaving_before_the_change_can_be_made_is_not_used(self):
        assert self.changed(self.X, ("y", "Y", [("C1N", 9), ("U1N", 18)])) == []       # two minutes are needed
        assert len(self.changed(self.X, ("y", "Y", [("C1N", 10), ("U1N", 18)]))) == 1
        assert self.changed(self.X, ("y", "Y", [("C1N", 10), ("U1N", 18)]), change_spare_min=1) == []

    def test_a_change_to_another_station_the_timetable_joins(self):
        (way,) = self.changed(self.X, ("y", "Y", [("C2N", 11), ("U1N", 18)]))
        assert (way["change"]["at"], way["change"]["to"]) == ("Cross St", "Cross St Lower")

    def test_no_change_where_the_timetable_lists_none(self):
        assert self.changed(self.X, ("y", "Y", [("C1N", 11), ("U1N", 18)]), changes={}) == []

    def test_a_later_train_of_the_same_line_the_same_way_is_not_a_change(self):
        assert self.changed(self.X, ("x2", "X", [("C1S", 12), ("U1S", 18)])) == []

    def test_of_first_trains_making_the_same_second_the_last_to_leave_is_kept(self):
        (way,) = self.changed(("early", "X", [("M1S", 2), ("C1S", 5), ("E1S", 20)]), self.X,
                              ("y", "Y", [("C1N", 11), ("U1N", 18)]))
        assert way["leaves"] == NOW + 300

    def test_a_change_at_a_station_you_could_walk_to_is_not_offered(self):
        assert self.changed(self.X, ("y", "Y", [("C1N", 11), ("U1N", 18)]), max_walk_miles=0.8) == []


class TestOfferedChanges:
    def way(self, walk, out, train=None, changes=0):
        return {"walk_min": walk, "walk_out_min": out, "changes": changes,
                "rail": train and {"leaves": NOW + train * 60, "arrives": NOW + (train + 30) * 60}}

    def offered(self, single, changed, **settings):
        return [way["why"] for way in subway_way.offered_changes(single, changed, {**SETTINGS, **settings})]

    def test_no_single_train_and_every_change_is_offered(self):
        assert self.offered([], [self.way(2, 2, changes=1)]) == ["no single train does it"]
        assert self.offered([], [self.way(2, 2, changes=1)], change_if_no_single_train=False) == []

    def test_a_single_train_with_a_fair_walk_and_no_change_is_offered(self):
        assert self.offered([self.way(1, 9)], [self.way(1, 4, changes=1)]) == []

    def test_too_much_walking_and_a_change_with_less_is_offered(self):
        assert self.offered([self.way(8, 12)], [self.way(8, 4, changes=1)]) == ["less walking"]
        assert self.offered([self.way(8, 12)], [self.way(8, 9, changes=1)]) == []      # not less by enough
        assert self.offered([self.way(8, 12)], [self.way(8, 4, changes=1)], change_if_walk_over_min=None) == []
        assert self.offered([self.way(1, 9)], [self.way(1, 2, changes=1)], change_if_walk_over_min=5) == ["less walking"]

    def test_a_change_that_makes_an_earlier_rail_train_is_offered(self):
        single, changed = [self.way(1, 9, train=40)], [self.way(1, 4, train=20, changes=1)]
        assert self.offered(single, changed) == ["home sooner"]
        assert self.offered(single, changed, change_for_earlier_rail=False) == []
        assert self.offered(single, [self.way(1, 4, train=40, changes=1)]) == []        # the same train


class TestRailTrain:
    TRAINS = {"Rail Terminal": [{"leaves": NOW + 20 * 60, "arrives": NOW + 50 * 60, "to": "Home"},
                                {"leaves": NOW + 50 * 60, "arrives": NOW + 80 * 60, "to": "Home"}]}

    def test_of_the_rides_that_can_be_made_the_one_home_first_is_named(self):
        trains = {"Rail Terminal": [
            {"leaves": NOW + 20 * 60, "arrives": NOW + 70 * 60, "changes": 0},      # straight there, but slow
            {"leaves": NOW + 25 * 60, "arrives": NOW + 55 * 60, "changes": 1}]}     # a change, home sooner
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], trains, {**SETTINGS})
        assert (way["rail"]["changes"], way["rail"]["arrives"]) == (1, NOW + 55 * 60)

    def test_a_change_that_saves_too_little_loses_to_the_straight_train(self):
        trains = {"Rail Terminal": [
            {"leaves": NOW + 20 * 60, "arrives": NOW + 60 * 60, "changes": 0},
            {"leaves": NOW + 25 * 60, "arrives": NOW + 55 * 60, "changes": 1}]}     # five minutes sooner
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], trains, {**SETTINGS})
        assert way["rail"]["changes"] == 0
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], trains, {**SETTINGS, "rail_change_saves_min": 5})
        assert way["rail"]["changes"] == 1

    LATE = {"Rail Terminal": [
        {"leaves": NOW + 10 * 60, "expected": NOW + 16 * 60, "arrives": NOW + 45 * 60, "changes": 0},   # 6 late
        {"leaves": NOW + 40 * 60, "expected": NOW + 40 * 60, "arrives": NOW + 70 * 60, "changes": 0}]}

    def test_a_train_past_its_time_but_listed_late_is_a_chance_not_the_ride(self):
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], self.LATE, {**SETTINGS})
        assert way["rail"]["leaves"] == NOW + 40 * 60
        assert (way["rail_chance"]["leaves"], way["rail_chance"]["late_min"]) == (NOW + 10 * 60, 6)

    def test_with_chances_off_it_is_not_mentioned(self):
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], self.LATE, {**SETTINGS, "rail_late_chances": False})
        assert way["rail"]["leaves"] == NOW + 40 * 60 and "rail_chance" not in way

    def test_a_late_train_you_cannot_reach_even_late_is_no_chance(self):
        (way,) = subway_way.with_rail_trains([self.way(15, 0)], self.LATE, {**SETTINGS})
        assert way["rail_chance"] is None

    def test_the_order_never_goes_by_a_chance(self):
        with_chance, sure = self.way(12, 9), self.way(12, 0)
        settings = {**SETTINGS, "order": "rail_train", "home_station": "Home"}
        found = subway_way.in_order(subway_way.with_rail_trains([with_chance, sure], self.LATE, settings), settings)
        assert [w["walk_min"] for w in found] == [0, 9]

    def test_a_change_that_needs_a_late_train_is_a_chance(self):
        trains = {"Rail Terminal": [
            {"leaves": NOW + 20 * 60, "expected": NOW + 20 * 60, "arrives": NOW + 50 * 60, "changes": 1,
             "change_if_late": 4},
            {"leaves": NOW + 20 * 60, "expected": NOW + 20 * 60, "arrives": NOW + 70 * 60, "changes": 0}]}
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], trains, {**SETTINGS})
        assert (way["rail"]["changes"], way["rail_chance"]["changes"], way["rail_chance"]["late_min"]) == (0, 1, 4)

    def test_with_no_straight_train_a_change_is_named(self):
        trains = {"Rail Terminal": [{"leaves": NOW + 25 * 60, "arrives": NOW + 55 * 60, "changes": 1}]}
        (way,) = subway_way.with_rail_trains([self.way(12, 0)], trains, {**SETTINGS})
        assert way["rail"]["changes"] == 1

    def way(self, at_min, walk, out=1):
        return {"station": "Rail Terminal", "at_station": NOW + at_min * 60, "walk_min": walk, "walk_out_min": out}

    def made(self, *some, **changed):
        settings = {**SETTINGS, "order": "rail_train", "home_station": "Home", **changed}
        return subway_way.in_order(subway_way.with_rail_trains(list(some), self.TRAINS, settings), settings)

    def test_each_way_names_the_train_it_makes_and_the_minutes_to_spare(self):
        (way,) = self.made(self.way(12, 0))
        assert (way["rail"]["leaves"], way["rail"]["spare_min"]) == (NOW + 20 * 60, 8)

    def test_a_train_leaving_as_you_get_there_is_not_made(self):
        (way,) = self.made(self.way(19, 0))
        assert way["rail"]["leaves"] == NOW + 50 * 60
        assert self.made(self.way(19, 0), rail_spare_min=1)[0]["rail"]["leaves"] == NOW + 20 * 60

    def test_the_same_train_made_the_least_walking_comes_first(self):
        sooner_but_far, later_but_near = self.way(10, 8), self.way(15, 0)
        assert [w["walk_min"] for w in self.made(sooner_but_far, later_but_near)] == [0, 8]

    def test_an_earlier_train_beats_less_walking(self):
        makes_first, misses_it = self.way(15, 8), self.way(25, 0)
        assert [w["walk_min"] for w in self.made(misses_it, makes_first)] == [8, 0]

    def test_the_walk_out_counts_as_walking(self):
        assert [w["walk_out_min"] for w in self.made(self.way(10, 2, out=9), self.way(12, 0, out=1))] == [1, 9]

    def test_walks_within_a_few_minutes_are_the_same_kind_and_the_sooner_way_wins(self):
        a_minute_less_walk, more_to_spare = self.way(16, 0), self.way(14, 1)
        assert [w["walk_min"] for w in self.made(a_minute_less_walk, more_to_spare)] == [1, 0]

    def test_how_close_counts_as_the_same_is_a_setting(self):
        some = (self.way(16, 0), self.way(14, 4))
        assert [w["walk_min"] for w in self.made(*some)] == [4, 0]
        assert [w["walk_min"] for w in self.made(*some, same_walk_min=3)] == [0, 4]

    def test_the_kinds_are_measured_from_the_least_walk(self):
        found = self.made(self.way(18, 0), self.way(16, 4), self.way(10, 8))
        assert [w["walk_min"] for w in found] == [4, 0, 8]        # 8 is within 5 of 4 but not of the least

    def test_a_way_that_makes_no_train_comes_last(self):
        late = self.way(55, 0)
        found = self.made(late, self.way(15, 8))
        assert found[1]["rail"] is None and found[0]["walk_min"] == 8

    def test_ordering_by_rail_train_needs_a_home_station(self, tmp_path):
        with pytest.raises(ValueError, match="needs home_station"):
            load_settings({"order": "rail_train"}, path=tmp_path / "none.json")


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


class TestChangeSettings:
    def test_a_change_is_saved_and_only_what_was_changed(self, tmp_path):
        path = tmp_path / "s.json"
        settings = subway_way.change_settings({"max_walk_miles": 0.25, "order": "least_walk"}, path=path)
        assert (settings["max_walk_miles"], settings["order"]) == (0.25, "least_walk")
        assert json.loads(path.read_text()) == {"max_walk_miles": 0.25, "order": "least_walk"}

    def test_none_puts_a_setting_back_to_its_default(self, tmp_path):
        path = tmp_path / "s.json"
        subway_way.change_settings({"max_walk_miles": 0.25}, path=path)
        assert subway_way.change_settings({"max_walk_miles": None}, path=path)["max_walk_miles"] == 0.5
        assert json.loads(path.read_text()) == {}

    def test_a_change_that_cannot_stand_writes_nothing(self, tmp_path):
        path = tmp_path / "s.json"
        subway_way.change_settings({"max_walk_miles": 0.25}, path=path)
        for bad in ({"order": "rail_train"}, {"order": "fastest"}, {"max_changes": 3}, {"walk_speed": 4},
                    {"max_walk_miles": "far"}, {"rail_late_chances": "yes"}):
            with pytest.raises(ValueError):
                subway_way.change_settings(bad, path=path)
        assert json.loads(path.read_text()) == {"max_walk_miles": 0.25}

    def test_the_order_by_rail_train_goes_in_with_its_home_station(self, tmp_path):
        settings = subway_way.change_settings({"order": "rail_train", "home_station": "Home"}, path=tmp_path / "s.json")
        assert settings["order"] == "rail_train"

    def test_a_whole_number_will_do_for_a_setting_in_miles(self, tmp_path):
        assert subway_way.change_settings({"max_walk_miles": 1}, path=tmp_path / "s.json")["max_walk_miles"] == 1


class TestToStation:
    class Subway:
        def ensure_cache(self): pass
        def load_stops(self): return STOPS
        def load_routes(self): return {"X": {"route_short_name": "X"}}
        def load_transfers(self): return {}

    def run(self, monkeypatch, tmp_path, **kwargs):
        monkeypatch.setattr(subway_way, "SETTINGS_PATH", tmp_path / "none.json")
        monkeypatch.setattr(subway_way.subway_live, "feed_urls", lambda: ["x%2Fgtfs-x"])
        data = feed([("t", "X", [("M1S", 5), ("R1S", 11), ("E1S", 20)])])
        rail = lambda name: (name, *RAIL[name]) if name in RAIL else None
        return subway_way.to_station(*AT_MID, self.Subway(), rail, now=NOW, fetch=lambda url: data, **kwargs)

    def test_soonest_of_two_stations(self, monkeypatch, tmp_path):
        answer = self.run(monkeypatch, tmp_path, overrides={
            "station_choice": "soonest", "city_stations": ["Rail Terminal", "Other Terminal"]})
        assert [w["station"] for w in answer["ways"]] == ["Rail Terminal", "Other Terminal"]
        assert answer["problems"] == []

    def test_with_a_home_station_the_rail_trains_are_asked_once_per_station(self, monkeypatch, tmp_path):
        asked = []
        def rail_trains(station, home, after, max_changes, change_min, chances):
            asked.append((station, home, after))
            assert (max_changes, change_min, chances) == (1, 5, True)
            return [{"leaves": NOW + 30 * 60, "arrives": NOW + 60 * 60, "to": home}]
        answer = self.run(monkeypatch, tmp_path, asked="Rail Terminal", rail_trains=rail_trains,
                          overrides={"home_station": "Home", "order": "rail_train"})
        assert asked == [("Rail Terminal", "Home", NOW + 12 * 60)]
        assert answer["ways"][0]["rail"]["spare_min"] == 18

    def test_without_a_home_station_no_rail_train_is_looked_up(self, monkeypatch, tmp_path):
        answer = self.run(monkeypatch, tmp_path, asked="Rail Terminal")
        assert "rail" not in answer["ways"][0]

    def test_one_train_only_does_not_read_the_changes(self, monkeypatch, tmp_path):
        def none(self): raise AssertionError("the changes should not be read")
        monkeypatch.setattr(self.Subway, "load_transfers", none)
        answer = self.run(monkeypatch, tmp_path, asked="Rail Terminal", overrides={"max_changes": 0})
        assert [way["changes"] for way in answer["ways"]] == [0]

    def test_two_changes_of_rail_train_are_refused(self, tmp_path):
        with pytest.raises(ValueError, match="rail_max_changes"):
            load_settings({"rail_max_changes": 2}, path=tmp_path / "none.json")

    def test_two_changes_are_refused(self, tmp_path):
        with pytest.raises(ValueError, match="max_changes"):
            load_settings({"max_changes": 2}, path=tmp_path / "none.json")

    def test_a_station_the_skill_does_not_know_is_an_error(self, monkeypatch, tmp_path):
        with pytest.raises(ValueError, match="not a rail station"):
            self.run(monkeypatch, tmp_path, asked="Nowhere")
