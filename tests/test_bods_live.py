import contextlib
import io
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from transport_board.adapters.sources.bus_bods.live import LiveTracker, expected_at_stop, parse_siri_vm
from transport_board.adapters.sources.bus_bods.timetable import hms


def activity(noc="EXBU", origin_ref="FAR", origin_aimed="2026-11-11T11:00:00+00:00",
             recorded="2026-11-11T12:05:00+00:00", lat=52.0, lon=-0.995) -> str:
    """One SIRI-VM VehicleActivity, shaped like real BODS output. None omits an element."""

    def el(tag, value):
        return "" if value is None else f"<{tag}>{value}</{tag}>"

    location = "" if lat is None or lon is None else (
        f"<VehicleLocation><Longitude>{lon}</Longitude><Latitude>{lat}</Latitude></VehicleLocation>")
    return (
        f"<VehicleActivity>{el('RecordedAtTime', recorded)}"
        "<ValidUntilTime>2026-11-11T12:10:00+00:00</ValidUntilTime>"
        "<MonitoredVehicleJourney><LineRef>x1</LineRef><DirectionRef>inbound</DirectionRef>"
        f"{el('OperatorRef', noc)}{el('OriginRef', origin_ref)}"
        f"{el('OriginAimedDepartureTime', origin_aimed)}{location}<VehicleRef>0001</VehicleRef>"
        "</MonitoredVehicleJourney></VehicleActivity>"
    )


def siri(*activities: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Siri xmlns="http://www.siri.org.uk/siri" version="2.0">'
        "<ServiceDelivery><ResponseTimestamp>2026-11-11T12:05:00+00:00</ResponseTimestamp>"
        f"<VehicleMonitoringDelivery>{''.join(activities)}</VehicleMonitoringDelivery>"
        "</ServiceDelivery></Siri>"
    ).encode()


class ParseSiriVm(unittest.TestCase):
    def test_parses_a_full_report(self):
        (r,) = parse_siri_vm(siri(activity()))
        self.assertEqual((r.noc, r.origin_ref, r.lat, r.lon), ("EXBU", "FAR", 52.0, -0.995))
        self.assertEqual(r.origin_aimed, datetime(2026, 11, 11, 11, 0, tzinfo=timezone.utc))
        self.assertEqual(r.recorded_at, datetime(2026, 11, 11, 12, 5, tzinfo=timezone.utc))

    def test_missing_origin_fields_are_none(self):
        (r,) = parse_siri_vm(siri(activity(origin_ref=None, origin_aimed=None)))
        self.assertEqual((r.origin_ref, r.origin_aimed), (None, None))

    def test_activity_without_location_is_skipped(self):
        self.assertEqual(parse_siri_vm(siri(activity(lat=None))), [])

    def test_activity_without_operator_or_time_is_skipped(self):
        self.assertEqual(parse_siri_vm(siri(activity(noc=None), activity(recorded=None))), [])

    def test_a_malformed_report_is_skipped_alone(self):
        reports = parse_siri_vm(siri(
            activity(recorded="2026-11-11T12:05:00"),  # no UTC offset
            activity(lat="not-a-number"),
            activity(origin_aimed="yesterday"),
            activity(noc="GOOD"),
        ))
        self.assertEqual([r.noc for r in reports], ["GOOD"])

    def test_recorded_sample_parses(self):
        reports = parse_siri_vm((Path(__file__).parent / "fixtures" / "sirivm_sample.xml").read_bytes())
        self.assertTrue(reports)
        for r in reports:
            self.assertIsNotNone(r.recorded_at.tzinfo)
            self.assertTrue(49 < r.lat < 61 and -8 < r.lon < 2)


def T(h, m):
    return datetime(2026, 11, 11, h, m, tzinfo=timezone.utc)


# BEFORE, STOP, TOWN along a line of latitude, about 685 m apart; STOP is at index 1.
Z = timedelta(0)
PATH = [(52.0, -1.0, T(11, 50), Z), (52.0, -0.99, T(12, 10), Z), (52.0, -0.98, T(12, 30), Z)]
W = timedelta(minutes=3)
# Same line; STOP (index 1) has 3 minutes' waiting time.
WAIT_AT_STOP = [(52.0, -1.0, T(11, 50), Z), (52.0, -0.99, T(12, 10), W), (52.0, -0.98, T(12, 30), Z)]
# BEFORE, MID (3 min wait), STOP at index 2, TOWN.
WAIT_AT_MID = [(52.0, -1.0, T(11, 50), Z), (52.0, -0.99, T(12, 0), W),
               (52.0, -0.98, T(12, 10), Z), (52.0, -0.97, T(12, 20), Z)]


class ExpectedAtStop(unittest.TestCase):
    def assertNear(self, got, want):
        self.assertIsNotNone(got)
        self.assertLess(abs((got - want).total_seconds()), 5)

    def test_late_vehicle_halfway_to_stop(self):
        self.assertNear(expected_at_stop(PATH, 1, 52.0, -0.995, T(12, 5)), T(12, 15))

    def test_on_time_at_first_path_stop(self):
        self.assertNear(expected_at_stop(PATH, 1, 52.0, -1.0, T(11, 50)), T(12, 10))

    def test_early_vehicle_gives_earlier_time(self):
        self.assertNear(expected_at_stop(PATH, 1, 52.0, -0.995, T(11, 55)), T(12, 5))

    def test_vehicle_past_stop_gives_time_before_report(self):
        self.assertLess(expected_at_stop(PATH, 1, 52.0, -0.985, T(12, 25)), T(12, 25))

    def test_off_route_vehicle_is_rejected(self):
        self.assertIsNone(expected_at_stop(PATH, 1, 52.0036, -0.995, T(12, 5)))  # about 400 m north

    def test_vehicle_before_path_start_is_rejected(self):
        self.assertIsNone(expected_at_stop(PATH, 1, 52.0, -1.03, T(11, 30)))  # about 2 km west

    # Position is timed against arrivals (departure minus wait): halfway BEFORE->STOP is 11:58:30.
    def test_late_bus_catches_up_by_waiting_time_ahead(self):  # 6.5 late, 3 min wait at our stop
        self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(12, 5)), T(12, 13) + timedelta(seconds=30))

    def test_small_lateness_is_absorbed_not_turned_early(self):  # 2.5 late, 3 min wait
        self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(12, 1)), T(12, 10))

    def test_early_bus_ignores_waiting_time(self):  # 3.5 early
        self.assertNear(expected_at_stop(WAIT_AT_STOP, 1, 52.0, -0.995, T(11, 55)), T(12, 6) + timedelta(seconds=30))

    def test_late_bus_at_a_stop_leaves_at_once(self):  # at MID (arrive 11:57, depart 12:00) at 12:05
        self.assertNear(expected_at_stop(WAIT_AT_MID, 2, 52.0, -0.99, T(12, 5)), T(12, 15))

    def test_bus_waiting_at_a_timing_point_is_on_time(self):  # at MID at 11:58, waiting to depart 12:00
        self.assertNear(expected_at_stop(WAIT_AT_MID, 2, 52.0, -0.99, T(11, 58)), T(12, 10))

    def test_waiting_time_between_bus_and_stop_counts(self):  # halfway BEFORE->MID (11:53:30), 6.5 late
        self.assertNear(expected_at_stop(WAIT_AT_MID, 2, 52.0, -0.995, T(12, 0)), T(12, 13) + timedelta(seconds=30))


def at_s(hour, minute, second=0):
    return datetime(2026, 11, 11, hour, minute, second, tzinfo=timezone.utc)


def iso(hour, minute):
    return at_s(hour, minute).isoformat()


def call(**changes):
    """One cached call, as build_cache writes it: the 12:10 from the example path."""
    c = {
        "time": "12:10:00", "dates": [f"202611{d:02d}" for d in range(4, 19)],
        "operator": "Example Buses", "noc": "EXBU", "service": "X1", "destination": "Town",
        "calls_at": ["TOWN"], "origin": "FAR", "origin_time": "11:00:00",
        "path": [[52.0, -1.0, "11:50:00", 0], [52.0, -0.99, "12:10:00", 0], [52.0, -0.98, "12:30:00", 0]], "at": 1,
    }
    c.update(changes)
    return c


def upcoming(*calls):
    """Calls as BodsSource hands them over: (call, scheduled, service day start), all on the 11th."""
    start = at_s(0, 0)
    return [(c, start + hms(c["time"]), start) for c in calls or [call()]]


class LiveTracking(unittest.TestCase):
    """The Live tracker with a stubbed SIRI-VM feed."""

    def setUp(self):
        self.fetches = []
        self.live = []  # activities the stub feed returns
        self.feed_error = None  # exception the stub feed raises
        self.tracker = LiveTracker(self.fetch, "SECRETKEY", timedelta(minutes=18))

    def fetch(self, bbox, key):
        self.fetches.append((bbox, key))
        if self.feed_error:
            raise self.feed_error
        return siri(*self.live)

    def expected(self, now, *calls):
        """The expected time of the only call (by default the 12:10)."""
        (when,) = self.tracker.expected(upcoming(*calls), now)
        return when

    def assertNear(self, got, want):
        self.assertIsNotNone(got)
        self.assertLess(abs((got - want).total_seconds()), 5)

    def test_matched_vehicle_sets_expected(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]  # halfway BEFORE->STOP, 5 min late
        self.assertNear(self.expected(at_s(12, 5)), at_s(12, 15))
        self.assertEqual(self.fetches[0][1], "SECRETKEY")
        min_lon, min_lat, max_lon, max_lat = self.fetches[0][0]
        self.assertTrue(min_lon < -1.0 and max_lon > -0.98 and min_lat < 52.0 < max_lat)

    def test_waiting_time_in_the_cache_reaches_the_estimate(self):
        path = [[52.0, -1.0, "11:50:00", 0], [52.0, -0.99, "12:10:00", 180], [52.0, -0.98, "12:30:00", 0]]
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]  # 6.5 late against arrival 12:07, 3 min wait
        self.assertNear(self.expected(at_s(12, 5), call(path=path)), at_s(12, 13) + timedelta(seconds=30))

    def test_live_failure_falls_back_without_leaking_key(self):
        self.feed_error = OSError("bad request to /datafeed/?api_key=SECRETKEY")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(self.expected(at_s(12, 5)))
            self.assertIsNone(self.expected(at_s(12, 5, 20)))
        self.assertEqual(err.getvalue().count("bus live data unavailable"), 1)
        self.assertNotIn("SECRETKEY", err.getvalue())

    def test_old_report_is_ignored(self):
        self.live = [activity(recorded=iso(11, 59), lon=-0.995)]  # six minutes old
        self.assertIsNone(self.expected(at_s(12, 5)))

    def test_unmatchable_reports_are_ignored(self):
        for live in ([activity(recorded=iso(12, 5), lon=-0.995, origin_aimed=None)],
                     [activity(recorded=iso(12, 5), lon=-0.995, origin_ref="ELSEWHERE")]):
            with self.subTest(live=live):
                self.live = live
                self.assertIsNone(LiveTracker(self.fetch, "K", timedelta(minutes=18)).expected(upcoming(), at_s(12, 5))[0])
        # Two calls that look the same to the live feed: neither takes the lateness.
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]
        self.assertEqual(self.tracker.expected(upcoming(call(), call(time="12:12:00")), at_s(12, 5)), [None, None])

    def test_requests_are_rationed(self):
        self.expected(at_s(11, 50))  # the 12:10 is 20 min away; live_lead is 18
        self.assertEqual(len(self.fetches), 0)
        for second in (0, 20, 40):
            self.expected(at_s(11, 52, second))
        self.assertEqual(len(self.fetches), 1)
        self.expected(at_s(11, 53))
        self.assertEqual(len(self.fetches), 2)

    def test_failed_fetch_backs_off(self):
        self.feed_error = OSError("down")
        with contextlib.redirect_stderr(io.StringIO()):
            polls = [(at_s(12, 5), 1), (at_s(12, 5, 30), 1), (at_s(12, 5, 50), 1),
                     (at_s(12, 6), 2), (at_s(12, 7, 59), 2), (at_s(12, 8), 3)]
            for when, fetches in polls:
                if when == at_s(12, 8):
                    self.feed_error = None
                self.expected(when)
                self.assertEqual(len(self.fetches), fetches, when)
            self.expected(at_s(12, 9))  # success resets: back to once a minute
        self.assertEqual(len(self.fetches), 4)

    def test_late_bus_is_followed_after_its_scheduled_time(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995)]
        self.assertNear(self.expected(at_s(12, 5)), at_s(12, 15))
        # 12:12: its scheduled time has passed and nothing else is due, but it is still followed.
        self.live = [activity(recorded=iso(12, 12), lon=-0.9915)]  # where it should have been at 12:07
        self.assertNear(self.expected(at_s(12, 12)), at_s(12, 15))
        self.assertEqual(len(self.fetches), 2)
        self.expected(at_s(12, 16))  # its expected time has passed: stop asking
        self.assertEqual(len(self.fetches), 2)

    def test_early_bus_stays_gone_after_it_leaves_the_path(self):
        self.live = [activity(recorded=iso(12, 6), lon=-0.985)]  # 4 min early, already past the stop
        self.assertLess(self.expected(at_s(12, 6)), at_s(12, 6))
        self.live = [activity(recorded=iso(12, 7), lon=-0.95)]  # 2 km on: off the path
        self.assertLess(self.expected(at_s(12, 7)), at_s(12, 7))  # still departed, not back as 12:10 *

    def test_two_buses_reporting_the_same_journey_are_both_ignored(self):
        self.live = [activity(recorded=iso(12, 5), lon=-0.995), activity(recorded=iso(12, 4), lon=-0.999)]
        self.assertIsNone(self.expected(at_s(12, 5)))

    def test_bus_from_another_first_stop_does_not_spoil_the_match(self):
        # Same operator and start time, but it started somewhere else: not a rival for this journey.
        self.live = [activity(recorded=iso(12, 5), lon=-0.995),
                     activity(recorded=iso(12, 5), lon=-0.991, origin_ref="ELSEWHERE")]
        self.assertNear(self.expected(at_s(12, 5)), at_s(12, 15))

    def test_request_box_covers_only_buses_that_need_live_data(self):
        far = call(time="15:10:00", origin_time="14:00:00",
                   path=[[53.5, -2.0, "14:50:00", 0], [53.5, -1.99, "15:10:00", 0]])
        self.tracker.expected(upcoming(call(), far), at_s(12, 5))
        min_lon, min_lat, max_lon, max_lat = self.fetches[0][0]
        self.assertLess(max_lat, 52.5)
        self.assertGreater(min_lon, -1.5)


if __name__ == "__main__":
    unittest.main()
