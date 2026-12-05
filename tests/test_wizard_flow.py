import http.client
import json
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

from tests.test_bus_bods import GTFS, WED
from transport_board.wizard.data import Place
from transport_board.wizard.flow import AGAIN, run

HOME = Place("1 High Street, Sometown", 52.001, -0.99, "east_midlands")  # 110 m from STOP


class ScriptedPrompts:
    def __init__(self, answers):
        self.answers = list(answers)
        self.said = []
        self.asked = []  # (message, default) of each text prompt

    def _next(self):
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def say(self, message):
        self.said.append(message)

    def text(self, message, default=""):
        self.asked.append((message, default))
        return self._next()

    def secret(self, message):
        return self._next()

    def confirm(self, message, default):
        return self._next()

    def select(self, message, choices):
        return self._next()

    def checkbox(self, message, choices):
        return self._next()

    def progress(self, message):
        import contextlib
        return contextlib.nullcontext(lambda done, total: None)


def write_gtfs(region, dest, progress=None):
    with zipfile.ZipFile(dest, "w") as z:
        for name, text in GTFS.items():
            z.writestr(name, text)


HAPPY = ["1 High Street", True, True, "STOP", ["Town"], "", "4", "2", " KEY ", "console"]


class WizardFlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.stubs = dict(geocode=lambda q: [HOME], download=write_gtfs, walk=lambda *a: 4)

    def go(self, answers, **override):
        prompts = ScriptedPrompts(answers)
        return run(prompts, self.dir, WED, **{**self.stubs, **override}), prompts

    def test_happy_path_writes_a_working_config(self):
        ok, prompts = self.go(HAPPY)
        self.assertTrue(ok)
        self.assertTrue(any("Walk 4 min, 2 min to spare" in m for m in prompts.said))
        config = tomllib.loads((self.dir / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual((config["feeds"][0]["origin"], config["destinations"], config["bods_api_key"]),
                         ("STOP", ["TOWN"], "KEY"))
        self.assertTrue((self.dir / "timetable_STOP.json").exists())
        self.assertFalse((self.dir / "timetable_download.zip.part").exists())
        self.assertTrue(any("Finding the bus stops near you" in m for m in prompts.said))
        self.assertIn(("X1: name to show on the board (Enter to keep X1)", ""), prompts.asked)
        self.assertTrue(any("sudo systemctl restart bus-board" in m for m in prompts.said))

    def test_service_names_use_the_timetable_service_name(self):
        def both_names(region, dest, progress=None):
            feed = dict(GTFS, **{"routes.txt": "route_id,agency_id,route_short_name,route_long_name,route_type\n"
                                               'R1,A1,"X1","Sometown Express",3\n'})
            with zipfile.ZipFile(dest, "w") as z:
                for name, text in feed.items():
                    z.writestr(name, text)

        answers = list(HAPPY)
        answers[5] = "Express"
        ok, _ = self.go(answers, download=both_names)
        self.assertTrue(ok)
        config = tomllib.loads((self.dir / "config.toml").read_text(encoding="utf-8"))
        cache = json.loads((self.dir / "timetable_STOP.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config["bus_service_names"]), {c["service"] for c in cache["calls"]})

    def test_unknown_address_asks_again(self):
        found = iter([[], [HOME]])
        ok, prompts = self.go(["nowhere"] + HAPPY, geocode=lambda q: next(found))
        self.assertTrue(ok)
        self.assertTrue(any("couldn't find" in m.lower() for m in prompts.said))

    def test_network_failure_on_lookup_asks_again(self):
        import http.client
        import json
        import urllib.error
        for error in (urllib.error.URLError("offline"), json.JSONDecodeError("bad", "", 0), KeyError("lat"),
                      TimeoutError("slow"), http.client.IncompleteRead(b""), AttributeError("x"),
                      TypeError("x")):
            with self.subTest(error=type(error).__name__):
                results = [error, [HOME]]

                def geocode(q):
                    r = results.pop(0)
                    if isinstance(r, Exception):
                        raise r
                    return r

                ok, prompts = self.go(["a"] + HAPPY, geocode=geocode)
                self.assertTrue(ok)
                self.assertTrue(any("couldn't look up" in m.lower() for m in prompts.said))
                (self.dir / "config.toml").unlink()

    def test_download_failure_writes_nothing(self):
        for error in (OSError("network down"), http.client.IncompleteRead(b"network down")):
            with self.subTest(error=type(error).__name__):
                def fail(region, dest, progress=None):
                    dest.write_bytes(b"half")
                    raise error

                ok, prompts = self.go(HAPPY[:3], download=fail)
                self.assertFalse(ok)
                self.assertEqual(list(self.dir.iterdir()), [])
                self.assertTrue(any("Couldn't download" in m for m in prompts.said))

    def test_cleanup_leaves_other_programs_files_alone(self):
        def board_busy_too(region, dest, progress=None):
            (dest.parent / "timetable_STOP.zip.part").write_bytes(b"the board's")  # a running board
            (dest.parent / "logs").mkdir()
            raise OSError("network down")

        ok, _ = self.go(HAPPY[:3], download=board_busy_too)
        self.assertFalse(ok)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["logs", "timetable_STOP.zip.part"])

    def test_cancel_writes_nothing(self):
        ok, prompts = self.go(HAPPY[:4] + [KeyboardInterrupt()])
        self.assertFalse(ok)
        self.assertEqual(list(self.dir.iterdir()), [])
        self.assertIn("Cancelled, nothing written.", prompts.said)

    def test_stale_download_part_is_removed(self):
        for answers in (HAPPY, HAPPY[:4] + [KeyboardInterrupt()]):
            with self.subTest(finished=answers is HAPPY):
                (self.dir / "timetable_download.zip.part").write_bytes(b"left by a killed run")
                self.go(answers)
                self.assertFalse((self.dir / "timetable_download.zip.part").exists())

    def test_ctrl_d_cancels_too(self):
        ok, prompts = self.go(HAPPY[:4] + [EOFError()])
        self.assertFalse(ok)
        self.assertEqual(list(self.dir.iterdir()), [])
        self.assertIn("Cancelled, nothing written.", prompts.said)

    def test_existing_config_kept_on_no(self):
        (self.dir / "config.toml").write_text("old", encoding="utf-8")
        ok, _ = self.go([False])
        self.assertFalse(ok)
        self.assertEqual((self.dir / "config.toml").read_text(encoding="utf-8"), "old")

    def test_replace_keeps_old_key(self):
        (self.dir / "config.toml").write_text('bods_api_key = "OLD"\n', encoding="utf-8")
        ok, _ = self.go([True] + HAPPY[:8] + [True, "console"])
        self.assertTrue(ok)
        config = tomllib.loads((self.dir / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["bods_api_key"], "OLD")

    def test_search_again_choice_then_a_place(self):
        other = Place("2 High Street, Sometown", 52.001, -0.99, "east_midlands")
        ok, _ = self.go(["a", AGAIN, "b", HOME] + HAPPY[2:], geocode=lambda q: [HOME, other])
        self.assertTrue(ok)

    def test_cancel_after_walk_removes_walk_cache(self):
        def walk(home, dest, cache_file):
            cache_file.write_text("{}", encoding="utf-8")
            return 4

        ok, _ = self.go(HAPPY[:7] + [KeyboardInterrupt()], walk=walk)
        self.assertFalse(ok)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_cancel_keeps_preexisting_walk_cache(self):
        (self.dir / "walk_cache.json").write_text("{}", encoding="utf-8")
        ok, _ = self.go(HAPPY[:7] + [KeyboardInterrupt()])
        self.assertEqual([p.name for p in self.dir.iterdir()], ["walk_cache.json"])

    def test_damaged_download_writes_nothing(self):
        ok, prompts = self.go(HAPPY[:3], download=lambda r, d, progress=None: d.write_bytes(b"not a zip"))
        self.assertFalse(ok)
        self.assertEqual(list(self.dir.iterdir()), [])
        self.assertTrue(any("damaged" in m for m in prompts.said))

    def test_no_stops_nearby_gives_up(self):
        far = Place("Far Away", 52.5, -1.0, "east_midlands")
        ok, prompts = self.go(["x", True, True], geocode=lambda q: [far])
        self.assertFalse(ok)
        self.assertTrue(any("1.2 km" in m for m in prompts.said))


if __name__ == "__main__":
    unittest.main()
