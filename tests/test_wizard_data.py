import unittest

from transport_board.wizard.data import Place, geocode, region_for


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


if __name__ == "__main__":
    unittest.main()
