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

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        feed = dict(GTFS)
        feed["stops.txt"] += "SETDOWN,Set Down,52.2,-1.0\nLAPSED,Lapsed,52.3,-1.0\n"
        feed["stop_times.txt"] += (
            'T_DAY,12:40:00,12:40:00,SETDOWN,4,"",1\n'  # runs today, but nobody can board
            'T_OLD,12:50:00,12:50:00,LAPSED,2,"",0\n'  # boardable, but its service has expired
        )
        self.zip = Path(tmp.name) / "gtfs.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            for name, text in feed.items():
                z.writestr(name, text)

    def test_nearby_stops_lists_services_and_headsigns(self):
        (stop,) = nearby_stops(self.zip, 52.001, -0.99, 600, WED)  # about 110 m north of STOP
        self.assertEqual((stop.stop_id, stop.name, stop.services, stop.headsigns),
                         ("STOP", "Stop", ("X1",), ("Town",)))
        self.assertLess(abs(stop.distance_m - 111), 5)

    def test_nearby_stops_sorted_and_limited(self):
        both = nearby_stops(self.zip, 52.0, -0.985, 1200, WED)  # BEFORE is 1030 m away
        self.assertEqual({s.stop_id for s in both}, {"BEFORE", "STOP", "TOWN"})
        self.assertEqual([s.distance_m for s in both], sorted(s.distance_m for s in both))
        self.assertEqual(len(nearby_stops(self.zip, 52.0, -0.985, 1200, WED, limit=1)), 1)

    def test_stop_with_only_set_down_trips_is_dropped(self):
        self.assertEqual(nearby_stops(self.zip, 52.2, -1.0, 300, WED), [])

    def test_stop_whose_service_has_expired_is_dropped(self):
        self.assertEqual(nearby_stops(self.zip, 52.3, -1.0, 300, WED), [])

    def test_stop_with_no_trips_in_trips_txt_is_dropped(self):
        self.assertEqual(nearby_stops(self.zip, 53.0, -1.0, 300, WED), [])

if __name__ == "__main__":
    unittest.main()
