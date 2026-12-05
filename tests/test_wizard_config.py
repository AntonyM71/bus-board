import dataclasses
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from transport_board.main import build
from transport_board.wizard.config_file import Answers, render_config

ANSWERS = Answers(home=(52.0, -1.0), region="east_midlands", stop_id="STOP", stop_name="High Street",
                  stop_location=(52.001, -1.0), destinations=["CC"], service_names={"X1": "express"},
                  walk_minutes=4, buffer_minutes=2, api_key="KEY", display="eink")


class RenderConfigTest(unittest.TestCase):
    def test_config_round_trips_and_builds_a_board(self):
        config = tomllib.loads(render_config(ANSWERS))
        self.assertEqual(config["feeds"], [{"name": "bus", "source": "bus_bods", "origin": "STOP",
                                            "location": [52.001, -1.0], "walk_minutes": 4}])
        self.assertEqual((config["destinations"], config["bods_api_key"], config["bus_service_names"]),
                         (["CC"], "KEY", {"X1": "express"}))
        with tempfile.TemporaryDirectory() as tmp, patch("transport_board.main.walk_minutes", return_value=4):
            build(config | {"display": "console"}, Path(tmp))  # raises if a key is missing or mistyped

    def test_awkward_text_round_trips(self):
        a = dataclasses.replace(ANSWERS, stop_name='St. Mary\'s "Gate"\nCafé', api_key="  KEY\n",
                                service_names={'X"1': 'Café "express"'})
        config = tomllib.loads(render_config(a))
        self.assertEqual(config["bods_api_key"], "KEY")
        self.assertEqual(config["bus_service_names"], {'X"1': 'Café "express"'})

    def test_no_renames_gives_empty_table(self):
        config = tomllib.loads(render_config(dataclasses.replace(ANSWERS, service_names={})))
        self.assertEqual(config["bus_service_names"], {})


if __name__ == "__main__":
    unittest.main()
