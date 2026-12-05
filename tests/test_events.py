import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cogs.events import parse_start_time


class EventTimeTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)

    def test_parses_offset_and_normalizes_to_utc(self):
        actual = parse_start_time("2026-12-10T18:30-06:00", now=self.now)
        self.assertEqual(actual, datetime(2026, 12, 11, 0, 30, tzinfo=timezone.utc))

    def test_accepts_utc_z_suffix(self):
        actual = parse_start_time("2026-12-10T18:30Z", now=self.now)
        self.assertEqual(actual, datetime(2026, 12, 10, 18, 30, tzinfo=timezone.utc))

    def test_requires_timezone(self):
        with self.assertRaisesRegex(ValueError, "timezone offset"):
            parse_start_time("2026-12-10T18:30", now=self.now)

    def test_rejects_invalid_or_past_times(self):
        with self.assertRaisesRegex(ValueError, "ISO-8601"):
            parse_start_time("next Thursday", now=self.now)
        with self.assertRaisesRegex(ValueError, "future"):
            parse_start_time("2026-12-05T11:59Z", now=self.now)


if __name__ == "__main__":
    unittest.main()
