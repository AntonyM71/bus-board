import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from transport_board.adapters.sources.bus_bods.live import expected_at_stop, parse_siri_vm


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


if __name__ == "__main__":
    unittest.main()
