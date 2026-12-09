import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from tests.test_bods_live import activity, siri
from transport_board.adapters.sources.bus_bods import BodsSource, build_cache
from transport_board.core.ports import SourceError

# A made-up GTFS feed. STOP is in the middle of each trip; TOWN comes after it.
WED = date(2026, 11, 11)
GTFS = {
    "agency.txt": 'agency_id,agency_name,agency_noc\nA1,"Example Buses",EXBU\n',
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon\n"
        "FAR,Far,52.0,-1.03\nBEFORE,Before,52.0,-1.0\nSTOP,Stop,52.0,-0.99\nTOWN,Town,52.0,-0.98\n"
        "DEPOT,Depot,52.1,-0.98\nNOT_STOP,Elsewhere,53.0,-1.0\n"
    ),
    "routes.txt": 'route_id,agency_id,route_short_name,route_long_name,route_type\nR1,A1,"X1","",3\n',
    "calendar.txt": (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "WEEKDAY,1,1,1,1,1,0,0,20260101,20271231\n"
        "SATURDAY,0,0,0,0,0,1,0,20260101,20271231\n"
        "EXPIRED,1,1,1,1,1,1,1,20250101,20251231\n"
    ),
    # Thursday the 12th is cancelled for WEEKDAY.
    "calendar_dates.txt": "service_id,date,exception_type\nWEEKDAY,20261112,2\n",
    "trips.txt": (
        "route_id,service_id,trip_id,trip_headsign\n"
        "R1,WEEKDAY,T_DAY,Town\n"
        "R1,WEEKDAY,T_LATE,Town\n"
        "R1,SATURDAY,T_SAT,Town\n"
        "R1,EXPIRED,T_OLD,Town\n"
        "R1,WEEKDAY,T_ELSEWHERE,Depot\n"
    ),
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence,stop_headsign,pickup_type\n"
        'T_DAY,11:00:00,11:00:00,FAR,0,"",0\n'  # 70 min before STOP: outside the path window
        'T_DAY,11:48:00,11:50:00,BEFORE,1,"",0\n'  # waits 2 minutes
        'T_DAY,12:10:00,12:10:00,STOP,2,"",0\n'
        'T_DAY,12:30:00,12:30:00,TOWN,3,"",0\n'
        'T_LATE,24:20:00,24:20:00,STOP,0,"",0\n'  # 00:20 the next morning
        'T_LATE,24:40:00,24:40:00,TOWN,1,"",0\n'
        'T_SAT,12:15:00,12:15:00,STOP,0,"",0\n'
        'T_SAT,12:35:00,12:35:00,TOWN,1,"",0\n'
        'T_OLD,12:20:00,12:20:00,STOP,0,"",0\n'
        'T_OLD,12:40:00,12:40:00,TOWN,1,"",0\n'
        'T_ELSEWHERE,12:05:00,12:05:00,STOP,0,"",1\n'  # set-down only: cannot board
        'T_ELSEWHERE,12:25:00,12:25:00,DEPOT,1,"",0\n'
        'T_OTHER,12:00:00,12:00:00,NOT_STOP,0,"",0\n'
    ),
}


class Clock:
    def __init__(self, now):
        self.value = now

    def now(self):
        return self.value


def at(day, hour, minute):
    return datetime(2026, 11, day, hour, minute, tzinfo=timezone.utc)


class BusBods(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.zip = self.dir / "gtfs.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in GTFS.items():
                z.writestr(name, text)

    def source(self, now):
        def download(region, dest):
            self.downloads.append(region)
            if self.offline:
                raise OSError("no network")
            dest.write_bytes(self.zip.read_bytes())

        self.downloads, self.offline = [], False
        self.clock = Clock(now)
        source = BodsSource(self.clock, "somewhere", self.dir, download)
        # Let any background refresh finish before the temp folder is removed.
        self.addCleanup(lambda: [t.join() for t in source._threads.values()])
        return source

    def departures(self, source):
        """Poll until the background download has finished."""
        try:
            return source.get_departures("STOP")
        except SourceError:
            source._threads["STOP"].join()
            return source.get_departures("STOP")

    def test_build_cache_keeps_boardable_trips_that_still_run(self):
        calls = {c["time"]: c for c in build_cache(self.zip, "STOP", WED)["calls"]}
        self.assertEqual(sorted(calls), ["12:10:00", "12:15:00", "24:20:00"])  # not expired, not set-down only
        day = calls["12:10:00"]
        self.assertEqual((day["operator"], day["service"], day["destination"]), ("Example Buses", "X1", "Town"))
        self.assertEqual(day["calls_at"], ["TOWN"])  # only stops after ours
        self.assertIn("20261111", day["dates"])
        self.assertNotIn("20261112", day["dates"])  # calendar_dates removal
        self.assertNotIn("20261114", day["dates"])  # Saturday

    def test_cache_v3_records_operator_origin_path_and_waits(self):
        cache = build_cache(self.zip, "STOP", WED)
        self.assertEqual(cache["version"], 3)
        day = {c["time"]: c for c in cache["calls"]}["12:10:00"]
        self.assertEqual((day["noc"], day["origin"], day["origin_time"]), ("EXBU", "FAR", "11:00:00"))
        self.assertEqual(day["path"], [[52.0, -1.0, "11:50:00", 120], [52.0, -0.99, "12:10:00", 0], [52.0, -0.98, "12:30:00", 0]])
        self.assertEqual(day["at"], 1)

    def test_stop_without_coordinates_gets_no_path(self):
        stops = GTFS["stops.txt"].replace("STOP,Stop,52.0,-0.99\n", "")
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in (GTFS | {"stops.txt": stops}).items():
                z.writestr(name, text)
        day = {c["time"]: c for c in build_cache(self.zip, "STOP", WED)["calls"]}["12:10:00"]
        self.assertEqual(day["path"], [])

    def test_unknown_stop_is_an_error(self):
        with self.assertRaises(SourceError):
            build_cache(self.zip, "NOWHERE", WED)

    def test_first_poll_reports_downloading_then_serves_scheduled_departures(self):
        source = self.source(at(11, 12, 0))
        with self.assertRaisesRegex(SourceError, "downloading"):
            source.get_departures("STOP")
        (d,) = self.departures(source)
        self.assertEqual(d.scheduled, at(11, 12, 10))
        self.assertIsNone(d.expected)  # timetable only: the core shows SCHEDULED_ONLY
        self.assertEqual(d.calls_at, frozenset({"TOWN"}))

    def test_after_midnight_trip_belongs_to_the_previous_service_day(self):
        source = self.source(at(11, 23, 30))
        self.departures(source)
        self.clock.value = at(12, 0, 5)  # Thursday: WEEKDAY is cancelled, but Wednesday's 24:20 still runs
        (d,) = source.get_departures("STOP")
        self.assertEqual(d.scheduled, at(12, 0, 20))

    def test_cache_is_reused_across_restarts_and_survives_failed_refreshes_for_a_week(self):
        self.departures(self.source(at(11, 12, 0)))

        source = self.source(at(11, 12, 5))  # restart, same day
        self.assertEqual(len(source.get_departures("STOP")), 1)
        self.assertEqual(self.downloads, [])

        self.offline = True
        self.clock.value = at(13, 12, 0)  # two days on: refresh is due but fails
        self.assertEqual(len(self.departures(source)), 1)  # Friday's 12:10, from the old cache
        self.assertEqual(self.downloads, ["somewhere"])
        source.get_departures("STOP")
        self.assertEqual(len(self.downloads), 1)  # no retry storm

        self.clock.value = at(19, 12, 0)  # eight days on: nothing trustworthy left
        with self.assertRaisesRegex(SourceError, "download failed"):
            source.get_departures("STOP")
            source._threads["STOP"].join()
            source.get_departures("STOP")


def at_s(hour, minute, second=0):
    return datetime(2026, 11, 11, hour, minute, second, tzinfo=timezone.utc)


def iso(hour, minute):
    return at_s(hour, minute).isoformat()


def call(**changes):
    """One cached call, as build_cache writes it: the 12:10 from Task 3's example path."""
    c = {
        "time": "12:10:00", "dates": [f"202611{d:02d}" for d in range(4, 19)],
        "operator": "Example Buses", "noc": "EXBU", "service": "X1", "destination": "Town",
        "calls_at": ["TOWN"], "origin": "FAR", "origin_time": "11:00:00",
        "path": [[52.0, -1.0, "11:50:00", 0], [52.0, -0.99, "12:10:00", 0], [52.0, -0.98, "12:30:00", 0]], "at": 1,
    }
    c.update(changes)
    return c


class LiveBusBods(unittest.TestCase):
    """The source with a ready cache on disk and a stubbed live feed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.fetches = []
        self.live = []  # activities the stub feed returns
        self.feed_error = None  # exception the stub feed raises

    def source(self, now, calls=None, version=3, api_key="SECRETKEY"):
        cache = {"built": now.date().isoformat(), "stop": "STOP", "calls": calls or [call()]}
        if version:
            cache["version"] = version
        (self.dir / "timetable_STOP.json").write_text(json.dumps(cache), encoding="utf-8")

        def fetch_live(bbox, key):
            self.fetches.append((bbox, key))
            if self.feed_error:
                raise self.feed_error
            return siri(*self.live)

        def download(region, dest):
            self.downloads.append(region)
            raise OSError("no network")

        self.downloads = []
        self.clock = Clock(now)
        source = BodsSource(self.clock, "somewhere", self.dir, download, api_key=api_key,
                            fetch_live=fetch_live, live_lead=timedelta(minutes=18))
        self.addCleanup(lambda: [t.join() for t in source._threads.values()])
        return source

    def expected(self, source):
        (d,) = [d for d in source.get_departures("STOP") if d.scheduled == at_s(12, 10)]
        return d.expected

    def assertNear(self, got, want):
        self.assertIsNotNone(got)
        self.assertLess(abs((got - want).total_seconds()), 5)

    def test_matched_vehicle_sets_expected(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]  # halfway BEFORE->STOP, 5 min late
        self.assertNear(self.expected(self.source(at_s(12, 5))), at_s(12, 15))
        self.assertEqual(self.fetches[0][1], "SECRETKEY")
        min_lon, min_lat, max_lon, max_lat = self.fetches[0][0]
        self.assertTrue(min_lon < -1.0 and max_lon > -0.98 and min_lat < 52.0 < max_lat)

    def test_waiting_time_in_the_cache_reaches_the_estimate(self):
        path = [[52.0, -1.0, "11:50:00", 0], [52.0, -0.99, "12:10:00", 180], [52.0, -0.98, "12:30:00", 0]]
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]  # 6.5 late against arrival 12:07, 3 min wait
        self.assertNear(self.expected(self.source(at_s(12, 5), calls=[call(path=path)])), at_s(12, 13) + timedelta(seconds=30))

    def test_no_key_never_fetches(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]
        self.assertIsNone(self.expected(self.source(at_s(12, 5), api_key=None)))
        self.assertEqual(self.fetches, [])

    def test_live_failure_falls_back_without_leaking_key(self):
        self.feed_error = OSError("bad request to /datafeed/?api_key=SECRETKEY")
        source = self.source(at_s(12, 5))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(self.expected(source))
            self.clock.value = at_s(12, 5, 20)
            self.assertIsNone(self.expected(source))
        self.assertEqual(err.getvalue().count("bus live data unavailable"), 1)
        self.assertNotIn("SECRETKEY", err.getvalue())

    def test_old_report_is_ignored(self):
        self.live = [activity(recorded=iso(11, 59), lon=-0.995)]  # six minutes old
        self.assertIsNone(self.expected(self.source(at_s(12, 5))))

    def test_unmatchable_reports_are_ignored(self):
        for live in ([activity(recorded=iso(12, 5), lon=-0.995, origin_aimed=None)],
                     [activity(recorded=iso(12, 5), lon=-0.995, origin_ref="ELSEWHERE")]):
            with self.subTest(live=live):
                self.live = live
                self.assertIsNone(self.expected(self.source(at_s(12, 5))))
        # Two calls that look the same to the live feed: neither takes the lateness.
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]
        source = self.source(at_s(12, 5), calls=[call(), call(time="12:12:00")])
        self.assertEqual([d.expected for d in source.get_departures("STOP")], [None, None])

    def test_requests_are_rationed(self):
        source = self.source(at_s(11, 50))  # the 12:10 is 20 min away; live_lead is 18
        source.get_departures("STOP")
        self.assertEqual(len(self.fetches), 0)
        for second in (0, 20, 40):
            self.clock.value = at_s(11, 52, second)
            source.get_departures("STOP")
        self.assertEqual(len(self.fetches), 1)
        self.clock.value = at_s(11, 53)
        source.get_departures("STOP")
        self.assertEqual(len(self.fetches), 2)

    def test_failed_fetch_backs_off(self):
        self.feed_error = OSError("down")
        source = self.source(at_s(12, 5))
        with contextlib.redirect_stderr(io.StringIO()):
            polls = [(at_s(12, 5), 1), (at_s(12, 5, 30), 1), (at_s(12, 5, 50), 1),
                     (at_s(12, 6), 2), (at_s(12, 7, 59), 2), (at_s(12, 8), 3)]
            for when, fetches in polls:
                if when == at_s(12, 8):
                    self.feed_error = None
                self.clock.value = when
                source.get_departures("STOP")
                self.assertEqual(len(self.fetches), fetches, when)
            self.clock.value = at_s(12, 9)  # success resets: back to once a minute
            source.get_departures("STOP")
        self.assertEqual(len(self.fetches), 4)

    def test_late_bus_is_followed_after_its_scheduled_time(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]
        source = self.source(at_s(12, 5))
        self.assertNear(self.expected(source), at_s(12, 15))
        # 12:12: its scheduled time has passed and nothing else is due, but it is still followed.
        self.clock.value = at_s(12, 12)
        self.live = [activity(recorded=iso(12, 12), lon=-0.9915)]  # where it should have been at 12:07
        self.assertNear(self.expected(source), at_s(12, 15))
        self.assertEqual(len(self.fetches), 2)
        self.clock.value = at_s(12, 16)  # its expected time has passed: stop asking
        source.get_departures("STOP")
        self.assertEqual(len(self.fetches), 2)

    def test_early_bus_stays_gone_after_it_leaves_the_path(self):
        self.live = [activity(recorded=iso(12, 6), lon=-0.985)]  # 4 min early, already past the stop
        source = self.source(at_s(12, 6))
        self.assertLess(self.expected(source), at_s(12, 6))
        self.clock.value = at_s(12, 7)
        self.live = [activity(recorded=iso(12, 7), lon=-0.95)]  # 2 km on: off the path
        self.assertLess(self.expected(source), at_s(12, 7))  # still departed, not back as 12:10 *

    def test_two_buses_reporting_the_same_journey_are_both_ignored(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995), activity(recorded=iso(12, 4), lon=-0.999)]
        self.assertIsNone(self.expected(self.source(at_s(12, 5))))

    def test_bus_from_another_first_stop_does_not_spoil_the_match(self):
        # Same operator and start time, but it started somewhere else: not a rival for this journey.
        self.live = [activity(recorded=iso(12, 5), lon=-0.995),
                     activity(recorded=iso(12, 5), lon=-0.991, origin_ref="ELSEWHERE")]
        self.assertNear(self.expected(self.source(at_s(12, 5))), at_s(12, 15))

    def test_request_box_covers_only_buses_that_need_live_data(self):
        far = call(time="15:10:00", origin_time="14:00:00",
                   path=[[53.5, -2.0, "14:50:00"], [53.5, -1.99, "15:10:00"]])
        self.source(at_s(12, 5), calls=[call(), far]).get_departures("STOP")
        min_lon, min_lat, max_lon, max_lat = self.fetches[0][0]
        self.assertLess(max_lat, 52.5)
        self.assertGreater(min_lon, -1.5)

    def test_old_cache_is_served_and_rebuilt(self):
        old = call()
        for key in ("noc", "origin", "origin_time", "path", "at"):
            del old[key]
        source = self.source(at_s(12, 5), calls=[old], version=None)
        self.assertIsNone(self.expected(source))  # timetable times while the new cache builds
        source._threads["STOP"].join()
        self.assertEqual(self.downloads, ["somewhere"])
        self.assertEqual(self.fetches, [])


if __name__ == "__main__":
    unittest.main()
