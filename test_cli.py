import contextlib
import io
import json
import os
import tempfile
import unittest

import cli

LOG = """\
2026-12-19 08:00:00 INFO app.http: GET /api/products 200 in 40 ms
2026-12-19 14:02:11 ERROR app.db: Query timed out after 5003 ms
Traceback (most recent call last):
psycopg2.OperationalError: statement timeout
2026-12-19 14:03:09 ERROR app.db: Query timed out after 4998 ms
2026-12-19 14:09:04 CRITICAL app.db: Connection pool exhausted
"""


def run(*argv):
    """Run the CLI and return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as exit_:  # argparse errors
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.path = os.path.join(cls.directory.name, "app.log")
        with open(cls.path, "w", encoding="utf-8") as handle:
            handle.write(LOG)
        cls.empty = os.path.join(cls.directory.name, "empty.log")
        open(cls.empty, "w").close()

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_stats(self):
        code, out, _ = run("stats", self.path, "--color", "never")
        self.assertEqual(code, 0)
        self.assertIn("Entries", out)
        self.assertIn("Error rate", out)
        self.assertIn("app.db", out)
        self.assertNotIn("\033[", out)

    def test_stats_json(self):
        code, out, _ = run("stats", self.path, "--json")
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["total"], 4)
        self.assertEqual(data["by_level"]["ERROR"], 2)

    def test_stats_respects_filters(self):
        _, out, _ = run("stats", self.path, "--json", "--level", "critical")
        self.assertEqual(json.loads(out)["total"], 1)

    def test_show_everything(self):
        code, out, err = run("show", self.path, "--color", "never")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("ERROR"), 2)
        self.assertIn("psycopg2.OperationalError", out)
        self.assertIn("4 of 4 entries shown", err)

    def test_show_filters_and_tail(self):
        _, out, err = run("show", self.path, "--min-level", "error", "--tail", "1", "--color", "never")
        self.assertIn("CRITICAL", out)
        self.assertNotIn("ERROR", out)
        self.assertIn("1 of 4 entries shown", err)

    def test_show_head(self):
        _, out, _ = run("show", self.path, "--head", "1", "--color", "never")
        self.assertIn("INFO", out)
        self.assertNotIn("CRITICAL", out)

    def test_show_grep_and_regex(self):
        _, out, _ = run("show", self.path, "--grep", "POOL", "--color", "never")
        self.assertIn("Connection pool exhausted", out)
        _, out, _ = run("show", self.path, "--regex", r"after \d{4} ms", "--color", "never")
        self.assertEqual(out.count("ERROR"), 2)

    def test_show_since(self):
        _, out, _ = run("show", self.path, "--since", "2026-12-19 14:05", "--color", "never")
        self.assertIn("CRITICAL", out)
        self.assertNotIn("ERROR", out)

    def test_top(self):
        code, out, _ = run("top", self.path, "-n", "1", "--color", "never")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "2  Query timed out after <n> ms")

    def test_no_matches(self):
        code, out, err = run("show", self.path, "--grep", "nothing like this")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("No entries match", err)

    def test_missing_file(self):
        code, _, err = run("stats", os.path.join(self.directory.name, "nope.log"))
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_file_without_entries(self):
        code, _, err = run("stats", self.empty)
        self.assertEqual(code, 1)
        self.assertIn("no log entries", err)

    def test_bad_regex(self):
        code, _, err = run("show", self.path, "--regex", "(oops")
        self.assertEqual(code, 2)
        self.assertIn("invalid regular expression", err)

    def test_bad_arguments(self):
        self.assertEqual(run("show", self.path, "--level", "loud")[0], 2)
        self.assertEqual(run("show", self.path, "--since", "yesterday")[0], 2)
        self.assertEqual(run("show", self.path, "--head", "0")[0], 2)
        self.assertEqual(run("show", self.path, "--head", "1", "--tail", "1")[0], 2)
        self.assertEqual(run()[0], 2)

    def test_colors(self):
        _, out, _ = run("show", self.path, "--color", "always")
        self.assertIn("\033[", out)


class RenderHelperTests(unittest.TestCase):
    def test_bar(self):
        self.assertEqual(cli.bar(0, 10, 10), "░" * 10)
        self.assertEqual(cli.bar(10, 10, 10), "█" * 10)
        self.assertEqual(cli.bar(1, 1000, 10), "█" + "░" * 9)  # never looks empty
        self.assertEqual(cli.bar(0, 0, 4), "░░░░")

    def test_sparkline(self):
        self.assertEqual(cli.sparkline([0, 4, 8]), "· ▅ █")
        self.assertEqual(cli.sparkline([0, 0]), "· ·")

    def test_format_duration(self):
        from datetime import timedelta

        self.assertEqual(cli.format_duration(timedelta(minutes=42)), "42m")
        self.assertEqual(cli.format_duration(timedelta(hours=12, minutes=46)), "12h 46m")
        self.assertEqual(cli.format_duration(timedelta(days=2, hours=3)), "2d 3h")


if __name__ == "__main__":
    unittest.main()
