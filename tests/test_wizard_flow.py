import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

from tests.test_bus_bods import GTFS, WED
from transport_board.wizard.data import Place
from transport_board.wizard.flow import run

HOME = Place("1 High Street, Sometown", 52.001, -0.99, "east_midlands")  # 110 m from STOP


class ScriptedPrompts:
    def __init__(self, answers):
        self.answers = list(answers)
        self.said = []

    def _next(self):
        answer = self.answers.pop(0)
        if isinstance(answer, KeyboardInterrupt):
            raise answer
        return answer

    def say(self, message):
        self.said.append(message)

    def text(self, message, default=""):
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
        ok, _ = self.go(HAPPY)
        self.assertTrue(ok)
        config = tomllib.loads((self.dir / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual((config["feeds"][0]["origin"], config["destinations"], config["bods_api_key"]),
                         ("STOP", ["TOWN"], "KEY"))
        self.assertTrue((self.dir / "timetable_STOP.json").exists())
        self.assertFalse((self.dir / "timetable_download.zip.part").exists())

    def test_unknown_address_asks_again(self):
        found = iter([[], [HOME]])
        ok, prompts = self.go(["nowhere"] + HAPPY, geocode=lambda q: next(found))
        self.assertTrue(ok)
        self.assertTrue(any("couldn't find" in m.lower() for m in prompts.said))

    def test_network_failure_on_lookup_asks_again(self):
        import json
        import urllib.error
        for error in (urllib.error.URLError("offline"), json.JSONDecodeError("bad", "", 0), KeyError("lat"),
                      TimeoutError("slow")):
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
        def fail(region, dest, progress=None):
            dest.write_bytes(b"half")
            raise OSError("network down")

        ok, prompts = self.go(HAPPY[:3], download=fail)
        self.assertFalse(ok)
        self.assertEqual(list(self.dir.iterdir()), [])
        self.assertTrue(any("network down" in m for m in prompts.said))

    def test_cancel_writes_nothing(self):
        ok, prompts = self.go(HAPPY[:4] + [KeyboardInterrupt()])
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

    def test_no_stops_nearby_gives_up(self):
        far = Place("Far Away", 52.5, -1.0, "east_midlands")
        ok, prompts = self.go(["x", True, True], geocode=lambda q: [far])
        self.assertFalse(ok)
        self.assertTrue(any("1.2 km" in m for m in prompts.said))


if __name__ == "__main__":
    unittest.main()
