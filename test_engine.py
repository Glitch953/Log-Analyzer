import unittest
from datetime import datetime

import engine

SAMPLE = [
    "# header line before any entry",
    "2026-12-19 08:00:00 INFO app.http: GET /api/products 200 in 40 ms",
    "2026-12-19 08:30:00 WARN app.auth: Failed login for user 1234 from 10.0.1.25",
    "2026-12-19 14:02:11 ERROR app.db: Query timed out after 5003 ms",
    "Traceback (most recent call last):",
    '  File "pool.py", line 88, in execute',
    "psycopg2.OperationalError: statement timeout",
    "",
    "2026-12-19 14:03:09 ERROR app.db: Query timed out after 4998 ms",
    "2026-12-19 14:09:04 CRITICAL app.db: Connection pool exhausted",
    "2026-12-19 20:00:00 DEBUG Cache refreshed",
]


class ParseLineTests(unittest.TestCase):
    def test_basic_line(self):
        entry = engine.parse_line("2026-12-19 14:32:01 ERROR app.db: Query timed out", 7)
        self.assertEqual(entry.line_no, 7)
        self.assertEqual(entry.timestamp, datetime(2026, 12, 19, 14, 32, 1))
        self.assertEqual(entry.level, "ERROR")
        self.assertEqual(entry.source, "app.db")
        self.assertEqual(entry.message, "Query timed out")

    def test_line_without_source(self):
        entry = engine.parse_line("2026-12-19 14:32:01 INFO Server started")
        self.assertIsNone(entry.source)
        self.assertEqual(entry.message, "Server started")

    def test_message_with_colon_but_no_source(self):
        entry = engine.parse_line("2026-12-19 14:32:01 INFO Connection failed: timeout")
        self.assertIsNone(entry.source)
        self.assertEqual(entry.message, "Connection failed: timeout")

    def test_brackets_millis_and_t_separator(self):
        entry = engine.parse_line("2026-12-19T14:32:01.250 [warning] disk almost full")
        self.assertEqual(entry.timestamp, datetime(2026, 12, 19, 14, 32, 1))
        self.assertEqual(entry.level, "WARNING")
        self.assertEqual(entry.message, "disk almost full")

    def test_level_aliases(self):
        self.assertEqual(engine.parse_line("2026-12-19 10:00:00 WARN x").level, "WARNING")
        self.assertEqual(engine.parse_line("2026-12-19 10:00:00 FATAL x").level, "CRITICAL")

    def test_level_only_line(self):
        entry = engine.parse_line("2026-12-19 10:00:00 INFO")
        self.assertEqual(entry.level, "INFO")
        self.assertEqual(entry.message, "")

    def test_rejects_non_entries(self):
        self.assertIsNone(engine.parse_line("Traceback (most recent call last):"))
        self.assertIsNone(engine.parse_line("2026-12-19 10:00:00 NOTALEVEL something"))
        self.assertIsNone(engine.parse_line("2026-13-45 10:00:00 INFO impossible date"))
        self.assertIsNone(engine.parse_line(""))


class ParseLinesTests(unittest.TestCase):
    def test_continuation_and_skipped(self):
        entries, skipped = engine.parse_lines(SAMPLE)
        self.assertEqual(len(entries), 6)
        self.assertEqual(skipped, 1)
        error = entries[2]
        self.assertEqual(error.headline, "Query timed out after 5003 ms")
        self.assertEqual(error.message.count("\n"), 3)
        self.assertIn("psycopg2.OperationalError", error.message)

    def test_line_numbers(self):
        entries, _ = engine.parse_lines(SAMPLE)
        self.assertEqual([e.line_no for e in entries][:3], [2, 3, 4])

    def test_empty_input(self):
        self.assertEqual(engine.parse_lines([]), ([], 0))


class HelperTests(unittest.TestCase):
    def test_parse_datetime_formats(self):
        self.assertEqual(engine.parse_datetime("2026-12-19"), datetime(2026, 12, 19))
        self.assertEqual(engine.parse_datetime("2026-12-19 14:30"), datetime(2026, 12, 19, 14, 30))
        self.assertEqual(engine.parse_datetime("2026-12-19T14:30:05"), datetime(2026, 12, 19, 14, 30, 5))

    def test_parse_datetime_invalid(self):
        with self.assertRaises(ValueError):
            engine.parse_datetime("yesterday")

    def test_parse_levels(self):
        self.assertEqual(engine.parse_levels("error, warn"), {"ERROR", "WARNING"})
        with self.assertRaises(ValueError):
            engine.parse_levels("error,loud")
        with self.assertRaises(ValueError):
            engine.parse_levels(" , ")

    def test_compile_pattern(self):
        self.assertTrue(engine.compile_pattern("TIMED").search("query timed out"))
        self.assertIsNone(engine.compile_pattern("TIMED", ignore_case=False).search("query timed out"))
        with self.assertRaises(ValueError):
            engine.compile_pattern("(unclosed")


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.entries, _ = engine.parse_lines(SAMPLE)

    def test_no_filters_returns_everything(self):
        self.assertEqual(len(engine.filter_entries(self.entries)), 6)

    def test_levels(self):
        result = engine.filter_entries(self.entries, levels={"ERROR"})
        self.assertEqual(len(result), 2)

    def test_min_level(self):
        result = engine.filter_entries(self.entries, min_level="ERROR")
        self.assertEqual([e.level for e in result], ["ERROR", "ERROR", "CRITICAL"])

    def test_since_and_until(self):
        result = engine.filter_entries(
            self.entries,
            since=datetime(2026, 12, 19, 14, 0),
            until=datetime(2026, 12, 19, 14, 5),
        )
        self.assertEqual(len(result), 2)

    def test_contains_is_case_insensitive_by_default(self):
        self.assertEqual(len(engine.filter_entries(self.entries, contains="TIMED OUT")), 2)
        self.assertEqual(
            len(engine.filter_entries(self.entries, contains="TIMED OUT", ignore_case=False)), 0
        )

    def test_contains_searches_stack_traces(self):
        self.assertEqual(len(engine.filter_entries(self.entries, contains="statement timeout")), 1)

    def test_regex(self):
        regex = engine.compile_pattern(r"after \d{4} ms")
        self.assertEqual(len(engine.filter_entries(self.entries, regex=regex)), 2)

    def test_filters_combine(self):
        result = engine.filter_entries(self.entries, levels={"ERROR"}, contains="5003")
        self.assertEqual(len(result), 1)


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.entries, _ = engine.parse_lines(SAMPLE)

    def test_normalize_message(self):
        self.assertEqual(
            engine.normalize_message("Query timed out after 5003 ms"),
            "Query timed out after <n> ms",
        )
        self.assertEqual(
            engine.normalize_message("Failed login for user 1234 from 10.0.1.25"),
            "Failed login for user <n> from <ip>",
        )
        self.assertEqual(engine.normalize_message("Crash at 0xDEADBEEF"), "Crash at <hex>")
        self.assertEqual(engine.normalize_message("Slow\nTraceback 123"), "Slow")

    def test_top_messages(self):
        top = engine.top_messages(self.entries, 2)
        self.assertEqual(top[0], ("Query timed out after <n> ms", 2))
        self.assertEqual(len(top), 2)

    def test_compute_stats(self):
        stats = engine.compute_stats(self.entries)
        self.assertEqual(stats.total, 6)
        self.assertEqual(stats.by_level["ERROR"], 2)
        self.assertEqual(stats.by_level["CRITICAL"], 1)
        self.assertEqual(stats.by_level["DEBUG"], 1)
        self.assertEqual(stats.by_hour[14], 3)
        self.assertEqual(stats.peak_hour, 14)
        self.assertEqual(stats.first, datetime(2026, 12, 19, 8, 0, 0))
        self.assertEqual(stats.last, datetime(2026, 12, 19, 20, 0, 0))
        self.assertAlmostEqual(stats.error_rate, 50.0)
        self.assertEqual(stats.top_sources[0], ("app.db", 3))

    def test_empty_stats(self):
        stats = engine.compute_stats([])
        self.assertEqual(stats.total, 0)
        self.assertEqual(stats.error_rate, 0.0)
        self.assertIsNone(stats.peak_hour)
        self.assertIsNone(stats.first)

    def test_to_dict_is_json_friendly(self):
        import json

        data = engine.compute_stats(self.entries).to_dict()
        self.assertEqual(json.loads(json.dumps(data))["total"], 6)
        self.assertEqual(data["first"], "2026-12-19 08:00:00")


if __name__ == "__main__":
    unittest.main()
