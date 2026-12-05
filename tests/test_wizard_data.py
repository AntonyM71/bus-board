import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.test_bus_bods import GTFS, WED
from transport_board.wizard.data import Place, geocode, nearby_stops, region_for


class WizardDataTest(unittest.TestCase):
    def test_region_for_maps_osm_names_to_bods(self):
        self.assertEqual(region_for("East of England"), "east_anglia")
        self.assertEqual(region_for("Yorkshire and the Humber"), "yorkshire")
        self.assertEqual(region_for("Greater London"), "london")
        self.assertEqual(region_for("east midlands"), "east_midlands")
        self.assertIsNone(region_for("Wales"))
        self.assertIsNone(region_for(None))

    def test_geocode_keeps_english_results_with_region(self):
        answer = [
            {"display_name": "1 High Street, Sometown", "lat": "52.0", "lon": "-1.0",
             "address": {"state": "England", "state_district": "East Midlands"}},
            {"display_name": "High Street, Cardiff", "lat": "51.4", "lon": "-3.1",
             "address": {"state": "Wales"}},
        ]
        seen = []
        places = geocode("1 High Street", fetch_json=lambda url: seen.append(url) or answer)
        self.assertEqual(places, [Place("1 High Street, Sometown", 52.0, -1.0, "east_midlands")])
        self.assertIn("addressdetails=1", seen[0])
        self.assertIn("q=1+High+Street", seen[0])

    def test_geocode_with_no_results_is_empty(self):
        self.assertEqual(geocode("zzzz", fetch_json=lambda url: []), [])

    def test_nearby_stops(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.zip = Path(tmp.name) / "gtfs.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in GTFS.items():
                z.writestr(name, text)
        (stop,) = nearby_stops(self.zip, 52.001, -0.99, 600, WED)  # about 110 m north of STOP
        self.assertEqual((stop.stop_id, stop.name, stop.services, stop.headsigns),
                         ("STOP", "Stop", ("X1",), ("Town",)))
        self.assertLess(abs(stop.distance_m - 111), 5)
        both = nearby_stops(self.zip, 52.0, -0.985, 1200, WED)  # between STOP and TOWN
        self.assertEqual({s.stop_id for s in both}, {"BEFORE", "STOP", "TOWN"})  # BEFORE is 1030 m away
        self.assertEqual(len(nearby_stops(self.zip, 52.0, -0.985, 1200, WED, limit=1)), 1)
        # NOT_STOP's only trip is not in trips.txt, so it has no running service.
        self.assertEqual(nearby_stops(self.zip, 53.0, -1.0, 300, WED), [])


if __name__ == "__main__":
    unittest.main()
