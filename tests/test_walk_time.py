import tempfile
import unittest
from pathlib import Path

from transport_board.adapters.system.walk_time import walk_minutes

HOME, STOP = [52.0, -1.0], [52.001, -1.001]


class WalkTime(unittest.TestCase):
    def test_caches_until_a_coordinate_changes_and_survives_failure(self):
        calls = []

        def fetch(a, b):
            calls.append((a, b))
            return 301.0  # seconds: rounds up to 6 minutes

        def down(a, b):
            raise OSError("no network")

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "walk_cache.json"
            self.assertEqual(walk_minutes(HOME, STOP, cache, fetch), 6)
            self.assertEqual(walk_minutes(HOME, STOP, cache, down), 6)  # cached: service not needed
            self.assertEqual(len(calls), 1)
            self.assertEqual(walk_minutes([52.5, -1.0], STOP, cache, fetch), 6)  # home moved: asks again
            self.assertEqual(len(calls), 2)
            self.assertIsNone(walk_minutes(HOME, [53.0, -1.0], cache, down))  # uncached and down


if __name__ == "__main__":
    unittest.main()
