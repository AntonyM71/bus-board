import unittest

from transport_board.wizard.regions import BY_CODE, BY_LABEL, REGIONS, region_for

# Address fields Nominatim gave (addressdetails=1) for real English places.
SEEN = [
    ("Leeds", {"state_district": "West Yorkshire", "ISO3166-2-lvl8": "GB-LDS"}, "yorkshire"),
    ("Sheffield", {"state_district": "South Yorkshire", "ISO3166-2-lvl8": "GB-SHF"}, "yorkshire"),
    ("Manchester", {"state_district": "Greater Manchester"}, "north_west"),
    ("Liverpool", {"state_district": "Liverpool City Region", "ISO3166-2-lvl8": "GB-LIV"}, "north_west"),
    ("Newcastle", {"state_district": "North East", "county": "Tyne and Wear"}, "north_east"),
    ("Birmingham", {"state_district": "West Midlands"}, "west_midlands"),
    ("Bristol", {"state_district": "West of England", "ISO3166-2-lvl6": "GB-BST"}, "south_west"),
    ("Norwich", {"county": "Norfolk", "ISO3166-2-lvl6": "GB-NFK"}, "east_anglia"),
    ("Brighton", {"ISO3166-2-lvl6": "GB-BNH"}, "south_east"),
    ("York", {"state_district": "York and North Yorkshire"}, "yorkshire"),
    ("Hull", {"state_district": "Hull and East Yorkshire"}, "yorkshire"),
    ("Carlisle", {"county": "Cumberland"}, "north_west"),
    ("Kendal", {"county": "Westmorland and Furness"}, "north_west"),
    ("Truro", {"ISO3166-2-lvl6": "GB-CON"}, "south_west"),
    ("Reading", {"ISO3166-2-lvl6": "GB-RDG"}, "south_east"),
    ("Leicester", {"ISO3166-2-lvl6": "GB-LCE"}, "east_midlands"),
    ("Matlock", {"ISO3166-2-lvl6": "GB-DBY"}, "east_midlands"),
    ("Bury St Edmunds", {"ISO3166-2-lvl6": "GB-SFK"}, "east_anglia"),
    ("Hexham", {"ISO3166-2-lvl6": "GB-NBL"}, "north_east"),
]


class RegionForTest(unittest.TestCase):
    def test_every_place_seen_maps_to_its_region(self):
        for town, address, region in SEEN:
            with self.subTest(town=town):
                self.assertEqual(region_for({"state": "England", **address}), region)

    def test_code_wins_over_a_label(self):
        self.assertEqual(region_for({"ISO3166-2-lvl8": "GB-LDS", "state_district": "North West"}), "yorkshire")

    def test_region_labels_still_match(self):
        self.assertEqual(region_for({"state_district": "East of England"}), "east_anglia")
        self.assertEqual(region_for({"state_district": "Greater London"}), "london")
        self.assertEqual(region_for({"state_district": "east midlands"}), "east_midlands")

    def test_table_names_only_bods_regions(self):
        self.assertLessEqual(set(BY_CODE.values()) | set(BY_LABEL.values()), set(REGIONS))
        self.assertTrue(all(code.startswith("GB-") and len(code) == 6 for code in BY_CODE))

    def test_unknown_gives_none(self):
        self.assertIsNone(region_for({"ISO3166-2-lvl6": "GB-ZZZ"}))
        self.assertIsNone(region_for({"ISO3166-2-lvl4": "GB-WLS", "state": "Wales"}))
        self.assertIsNone(region_for({}))


if __name__ == "__main__":
    unittest.main()
