import unittest
from datetime import datetime, timezone
from pathlib import Path

from transport_board.adapters.sources.bus_bods.live import parse_siri_vm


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

    def test_recorded_sample_parses(self):
        reports = parse_siri_vm((Path(__file__).parent / "fixtures" / "sirivm_sample.xml").read_bytes())
        self.assertTrue(reports)
        for r in reports:
            self.assertIsNotNone(r.recorded_at.tzinfo)
            self.assertTrue(49 < r.lat < 61 and -8 < r.lon < 2)


if __name__ == "__main__":
    unittest.main()
