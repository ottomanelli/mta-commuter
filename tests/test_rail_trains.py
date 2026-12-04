"""The rail trains a subway way can make, from a made-up timetable."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import mta
from gtfs import MTA_TZ


class Railroad:
    """Trains from A to B: one at 11:50 PM and one at 12:40 AM, both of the 3rd; one at 5:10 AM of the 4th."""
    DAYS = {"2026-12-03": [23 * 60 + 50, 24 * 60 + 40], "2026-12-04": [5 * 60 + 10]}

    def ensure_cache(self): pass
    def fetch_realtime(self): return {}
    def load_stops(self): return {"A": {"stop_name": "City"}, "B": {"stop_name": "Home"}}

    def find_trains(self, origin, dest, date, time_str, count, realtime):
        hours, minutes = time_str.split(":")
        after = int(hours) * 60 + int(minutes)
        return [{"depart": leaves, "arrive": leaves + 30, "destination": "Home", "route": "Branch",
                 "headsign": "East", "delay_min": 0, "status": "Scheduled"}
                for leaves in self.DAYS.get(date, []) if leaves >= after]


def at(day, hour, minute):
    return datetime(2026, 12, day, hour, minute, tzinfo=MTA_TZ).timestamp()


def test_after_midnight_the_trains_of_the_day_before_still_count(monkeypatch):
    monkeypatch.setattr(mta, "_get_system", lambda key: Railroad())
    trains = mta._rail_trains("City", "Home", at(4, 0, 25))
    assert [train["leaves"] for train in trains] == [at(4, 0, 40), at(4, 5, 10)]
    assert trains[0]["arrives"] == at(4, 1, 10)


def test_in_the_evening_the_trains_past_midnight_follow(monkeypatch):
    monkeypatch.setattr(mta, "_get_system", lambda key: Railroad())
    assert [train["leaves"] for train in mta._rail_trains("City", "Home", at(3, 23, 45))] == [
        at(3, 23, 50), at(4, 0, 40)]
