"""The rail ride home a subway way can make, from made-up timetables."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import mta
import rail_home
from gtfs import MTA_TZ


def at(day, hour, minute):
    return datetime(2026, 12, day, hour, minute, tzinfo=MTA_TZ).timestamp()


T = at(3, 17, 0)                      # five o'clock


def train(*stops, branch="Main", toward="East", late=0):
    """A train: (stop, minutes after five by the timetable) ... ; it leaves each stop the
    minute it arrives, and runs `late` minutes behind at every stop."""
    return {"branch": branch, "toward": toward,
            "stops": [(stop, T + (m + late) * 60, T + m * 60, T + (m + late) * 60) for stop, m in stops]}


class TestRides:
    def test_a_train_straight_there(self):
        (ride,) = rail_home.rides({"a": train(("City", 10), ("Mid", 30), ("Home", 45))}, "City", "Home", T)
        assert (ride["leaves"], ride["arrives"], ride["changes"]) == (T + 600, T + 2700, 0)

    def test_a_train_the_other_way_or_already_gone_is_not_a_ride(self):
        trains = {"back": train(("Home", 10), ("City", 40)), "gone": train(("City", -5), ("Home", 30))}
        assert rail_home.rides(trains, "City", "Home", T) == []

    def test_a_change_where_both_trains_stop(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60), branch="First"),
                  "b": train(("Other", 20), ("Mid", 36), ("Home", 50), branch="Second", toward="Home")}
        (ride,) = rail_home.rides(trains, "City", "Home", T)
        assert (ride["leaves"], ride["arrives"], ride["changes"], ride["branch"]) == (T + 600, T + 3000, 1, "First")
        assert ride["change"] == {"at": "Mid", "arrives": T + 1800, "leaves": T + 2160, "expected": T + 2160,
                                  "branch": "Second", "toward": "Home"}

    def test_a_change_needs_its_minutes(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60)),
                  "b": train(("Mid", 33), ("Home", 50))}
        assert rail_home.rides(trains, "City", "Home", T) == []
        assert len(rail_home.rides(trains, "City", "Home", T, change_min=3)) == 1

    def test_no_change_when_only_one_train_is_allowed(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60)),
                  "b": train(("Mid", 36), ("Home", 50))}
        assert rail_home.rides(trains, "City", "Home", T, max_changes=0) == []

    def test_a_change_that_is_home_no_sooner_than_a_later_straight_train_is_left_out(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60)),
                  "b": train(("Mid", 36), ("Home", 50)),
                  "straight": train(("City", 15), ("Home", 50))}
        assert [(ride["leaves"], ride["changes"]) for ride in rail_home.rides(trains, "City", "Home", T)] == [
            (T + 900, 0)]

    def test_a_change_that_is_home_sooner_is_kept_beside_the_straight_train(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60)),
                  "b": train(("Mid", 36), ("Home", 50)),
                  "slow": train(("City", 10), ("Home", 70))}
        assert sorted((ride["arrives"], ride["changes"]) for ride in rail_home.rides(trains, "City", "Home", T)) == [
            (T + 3000, 1), (T + 4200, 0)]

    def test_soonest_first(self):
        trains = {"late": train(("City", 40), ("Home", 70)), "soon": train(("City", 10), ("Home", 45))}
        assert [ride["leaves"] for ride in rail_home.rides(trains, "City", "Home", T)] == [T + 600, T + 2400]


class TestLateTrains:
    FIRST = train(("City", 10), ("Mid", 30), ("Elsewhere", 60))

    def test_a_late_first_train_does_not_make_a_change_it_would_miss(self):
        trains = {"a": train(("City", 10), ("Mid", 30), ("Elsewhere", 60), late=4), "b": train(("Mid", 36), ("Home", 50))}
        assert rail_home.rides(trains, "City", "Home", T) == []

    def test_a_change_that_needs_the_second_train_to_stay_late_is_not_planned_on(self):
        trains = {"a": self.FIRST, "b": train(("Mid", 32), ("Home", 50), late=6)}
        assert rail_home.rides(trains, "City", "Home", T) == []

    def test_asked_for_chances_it_is_given_and_marked(self):
        trains = {"a": self.FIRST, "b": train(("Mid", 32), ("Home", 50), late=6)}
        (ride,) = rail_home.rides(trains, "City", "Home", T, chances=True)
        assert (ride["change_if_late"], ride["change"]["leaves"], ride["change"]["expected"]) == (6, T + 1920, T + 2280)

    def test_a_change_that_works_on_the_timetable_is_not_a_chance(self):
        trains = {"a": self.FIRST, "b": train(("Mid", 36), ("Home", 50), late=6)}
        (ride,) = rail_home.rides(trains, "City", "Home", T, chances=True)
        assert "change_if_late" not in ride

    def test_a_first_train_past_its_time_but_listed_late_is_only_given_with_chances(self):
        trains = {"a": train(("City", -2), ("Home", 30), late=5)}
        assert rail_home.rides(trains, "City", "Home", T) == []
        (ride,) = rail_home.rides(trains, "City", "Home", T, chances=True)
        assert (ride["leaves"], ride["expected"]) == (T - 120, T + 180)


class Railroad:
    """A to B: 11:50 PM and 12:40 AM, both in the timetable of the 3rd; 5:10 AM in that of the 4th."""
    DAYS = {"2026-12-03": {"s3"}, "2026-12-04": {"s4"}}

    def ensure_cache(self): pass
    def fetch_realtime(self): return {"late": {"A": {"dep": at(3, 23, 55), "arr": None}}}
    def load_stops(self): return {"A": {"stop_name": "City"}, "B": {"stop_name": "Home"}}
    def load_routes(self): return {"r": {"route_long_name": "Branch"}}
    def load_active_services(self, date): return self.DAYS.get(date, set())

    def load_trips(self):
        return {name: {"service_id": service, "route_id": "r", "trip_headsign": "East"}
                for name, service in (("late", "s3"), ("past", "s3"), ("dawn", "s4"))}

    def load_stop_times(self):
        rows = []
        for trip, leaves, arrives in (("late", "23:50:00", "24:20:00"), ("past", "24:40:00", "25:10:00"),
                                      ("dawn", "05:10:00", "05:40:00")):
            rows += [{"trip_id": trip, "stop_id": "A", "stop_sequence": "1", "arrival_time": leaves, "departure_time": leaves},
                     {"trip_id": trip, "stop_id": "B", "stop_sequence": "2", "arrival_time": arrives, "departure_time": arrives}]
        return rows


class Daily(Railroad):
    """One train, the 9:10 AM, running every day under the same name; today's is 5 minutes late."""
    def fetch_realtime(self): return {"morning": {"A": {"dep": at(4, 9, 15), "arr": None}}}
    def load_active_services(self, date): return {"daily"}
    def load_trips(self): return {"morning": {"service_id": "daily", "route_id": "r", "trip_headsign": "East"}}

    def load_stop_times(self):
        return [{"trip_id": "morning", "stop_id": "A", "stop_sequence": "1", "arrival_time": "09:10:00", "departure_time": "09:10:00"},
                {"trip_id": "morning", "stop_id": "B", "stop_sequence": "2", "arrival_time": "09:40:00", "departure_time": "09:40:00"}]


def test_a_live_time_is_for_todays_train_not_the_same_train_yesterday(monkeypatch):
    monkeypatch.setattr(mta, "_get_system", lambda key: Daily())
    rides = mta._rail_trains("City", "Home", at(4, 9, 0), chances=True)
    assert [(ride["leaves"], ride["expected"]) for ride in rides] == [(at(4, 9, 10), at(4, 9, 15))]


class TestRailTrains:
    def test_after_midnight_the_trains_of_the_day_before_still_count(self, monkeypatch):
        monkeypatch.setattr(mta, "_get_system", lambda key: Railroad())
        trains = mta._rail_trains("City", "Home", at(4, 0, 25))
        assert [ride["leaves"] for ride in trains] == [at(4, 0, 40), at(4, 5, 10)]
        assert (trains[0]["arrives"], trains[0]["to"], trains[0]["branch"]) == (at(4, 1, 10), "Home", "Branch")

    def test_boarding_is_planned_on_the_timetable_and_the_live_time_kept_beside_it(self, monkeypatch):
        monkeypatch.setattr(mta, "_get_system", lambda key: Railroad())
        rides = mta._rail_trains("City", "Home", at(3, 23, 45))
        assert [(ride["leaves"], ride["expected"]) for ride in rides] == [
            (at(3, 23, 50), at(3, 23, 55)), (at(4, 0, 40), at(4, 0, 40))]
