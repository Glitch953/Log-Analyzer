"""Command line interface for Log Analyzer."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import timedelta
from typing import List, Optional

import engine

__version__ = "1.0.0"

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
LEVEL_STYLE = {
    "DEBUG": "\033[90m",
    "INFO": "\033[32m",
    "WARNING": "\033[33m",
    "ERROR": "\033[31m",
    "CRITICAL": "\033[1;97;41m",
}
# bars use plain foreground colors (the CRITICAL label has a red background)
BAR_STYLE = {**LEVEL_STYLE, "CRITICAL": "\033[35m"}
SPARK = "▁▂▃▄▅▆▇█"
BAR_WIDTH = 24


class Painter:
    """Adds ANSI colors to text, or leaves it alone when colors are off."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, style: str) -> str:
        if not self.enabled or not style:
            return text
        return f"{style}{text}{RESET}"

    def level(self, name: str, width: int = 0) -> str:
        return self(name.ljust(width), LEVEL_STYLE.get(name, ""))


def colors_enabled(mode: str, stream) -> bool:
    if mode == "always":
        return True
    if mode == "never":
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def enable_windows_ansi() -> None:
    """Turn on ANSI colors in the Windows console (no effect elsewhere)."""
    if os.name == "nt":
        os.system("")


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def bar(value: int, maximum: int, width: int = BAR_WIDTH) -> str:
    filled = round(width * value / maximum) if maximum > 0 else 0
    if value > 0 and filled == 0:
        filled = 1
    return "█" * filled + "░" * (width - filled)


def sparkline(values: List[int]) -> str:
    peak = max(values) if values else 0
    cells = []
    for value in values:
        if value == 0 or peak == 0:
            cells.append("·")
        else:
            cells.append(SPARK[max(0, min(len(SPARK) - 1, round(value / peak * (len(SPARK) - 1))))])
    return " ".join(cells)


def format_duration(delta: timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    days, minutes = divmod(minutes, 1440)
    hours, minutes = divmod(minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def render_stats(stats: engine.Stats, name: str, skipped: int, paint: Painter) -> str:
    lines = [paint(f"Log Analyzer  {name}", BOLD), ""]

    entries_text = f"{stats.total}"
    if skipped:
        entries_text += paint(f"  ({skipped} line{'s' if skipped != 1 else ''} skipped)", DIM)
    lines.append(f"  {paint('Entries', DIM)}     {entries_text}")
    if stats.first and stats.last:
        span = format_duration(stats.last - stats.first)
        lines.append(
            f"  {paint('Period', DIM)}      {stats.first:%Y-%m-%d %H:%M:%S} → "
            f"{stats.last:%Y-%m-%d %H:%M:%S}  ({span})"
        )
    lines.append(
        f"  {paint('Error rate', DIM)}  {stats.error_rate:.1f}%"
        + paint("  (ERROR + CRITICAL)", DIM)
    )

    lines += ["", paint("Levels", BOLD)]
    peak = max(stats.by_level.values()) if stats.total else 0
    for level in engine.LEVELS:
        count = stats.by_level[level]
        percent = 100.0 * count / stats.total if stats.total else 0.0
        lines.append(
            f"  {paint(level.ljust(9), LEVEL_STYLE[level])}"
            f"{paint(bar(count, peak), BAR_STYLE[level] if count else DIM)}"
            f"  {count:>4}  {percent:5.1f}%"
        )

    lines += ["", paint("Activity by hour", BOLD)]
    hours = [stats.by_hour[hour] for hour in range(24)]
    labels = [" "] * 47
    for hour in (0, 6, 12, 18):
        labels[hour * 2: hour * 2 + 2] = list(f"{hour:02d}")
    lines.append("  " + sparkline(hours))
    lines.append("  " + paint("".join(labels).rstrip(), DIM))
    if stats.peak_hour is not None:
        lines.append(
            f"  Peak: {stats.peak_hour:02d}:00 "
            + paint(f"({stats.by_hour[stats.peak_hour]} entries)", DIM)
        )

    if stats.top_sources:
        lines += ["", paint("Top sources", BOLD)]
        widest = max(len(source) for source, _ in stats.top_sources)
        for source, count in stats.top_sources:
            lines.append(f"  {source.ljust(widest)}  {count:>4}")

    return "\n".join(lines)


def render_entry(entry: engine.Entry, paint: Painter) -> str:
    source = f"{entry.source}: " if entry.source else ""
    head, *rest = entry.message.split("\n")
    lines = [
        f"{paint(entry.timestamp.strftime('%Y-%m-%d %H:%M:%S'), DIM)}  "
        f"{paint.level(entry.level, 8)}  {source}{head}"
    ]
    lines += [paint("    " + extra, DIM) for extra in rest]
    return "\n".join(lines)


def render_top(rows, paint: Painter) -> str:
    if not rows:
        return ""
    width = len(str(rows[0][1]))
    return "\n".join(
        f"  {paint(str(count).rjust(width), BOLD)}  {message}" for message, count in rows
    )


# --------------------------------------------------------------------------
# Arguments
# --------------------------------------------------------------------------

def _argument(parse):
    """Wrap a parser function that raises ValueError for argparse."""
    def wrapper(text: str):
        try:
            return parse(text)
        except ValueError as error:
            raise argparse.ArgumentTypeError(str(error)) from None
    return wrapper


def _level(text: str) -> str:
    level = engine.normalize_level(text)
    if level is None:
        raise ValueError(f"unknown level {text!r} (choose from {', '.join(engine.LEVELS)})")
    return level


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError("must be 1 or more")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="log-analyzer",
        description="Read a log file and show statistics, filtered entries and recurring problems.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("file", help="path to the log file")
    filters = common.add_argument_group("filters")
    filters.add_argument("-l", "--level", type=_argument(engine.parse_levels), metavar="LEVELS",
                         help="only these levels, comma-separated (e.g. error,warning)")
    filters.add_argument("--min-level", type=_argument(_level), metavar="LEVEL",
                         help="this level and anything more serious")
    filters.add_argument("--since", type=_argument(engine.parse_datetime), metavar="WHEN",
                         help="from this time on (YYYY-MM-DD [HH:MM[:SS]])")
    filters.add_argument("--until", type=_argument(engine.parse_datetime), metavar="WHEN",
                         help="up to this time (YYYY-MM-DD [HH:MM[:SS]])")
    filters.add_argument("-g", "--grep", metavar="TEXT", help="only messages containing TEXT")
    filters.add_argument("-r", "--regex", metavar="PATTERN",
                         help="only messages matching this regular expression")
    filters.add_argument("--case-sensitive", action="store_true",
                         help="make --grep and --regex case-sensitive")
    common.add_argument("--color", choices=("auto", "always", "never"), default="auto",
                        help="colored output (default: auto)")

    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    stats = sub.add_parser("stats", parents=[common], help="summary with counts per level and hour")
    stats.add_argument("--json", action="store_true", help="print the summary as JSON")
    stats.add_argument("--top", type=_argument(_positive), default=5, metavar="N",
                       help="how many sources to list (default: 5)")

    show = sub.add_parser("show", parents=[common], help="print the matching entries")
    group = show.add_mutually_exclusive_group()
    group.add_argument("--head", type=_argument(_positive), metavar="N", help="only the first N entries")
    group.add_argument("--tail", type=_argument(_positive), metavar="N", help="only the last N entries")

    top = sub.add_parser("top", parents=[common], help="most frequent messages")
    top.add_argument("-n", type=_argument(_positive), default=10, metavar="N",
                     help="how many messages to list (default: 10)")
    return parser


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def _load(args):
    """Read the file and apply the filters. Returns (all, matching, skipped)."""
    entries, skipped = engine.read_log(args.file)
    regex = None
    if args.regex:
        regex = engine.compile_pattern(args.regex, not args.case_sensitive)
    matching = engine.filter_entries(
        entries,
        levels=args.level,
        min_level=args.min_level,
        since=args.since,
        until=args.until,
        contains=args.grep,
        regex=regex,
        ignore_case=not args.case_sensitive,
    )
    return entries, matching, skipped


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # block characters on any console
        except (AttributeError, ValueError):
            pass

    args = build_parser().parse_args(argv)
    paint = Painter(colors_enabled(args.color, sys.stdout))
    if paint.enabled:
        enable_windows_ansi()

    try:
        everything, matching, skipped = _load(args)
    except OSError as error:
        print(f"log-analyzer: error: cannot read {args.file!r}: {error.strerror or error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"log-analyzer: error: {error}", file=sys.stderr)
        return 2

    if not everything:
        print(f"log-analyzer: no log entries found in {args.file!r}", file=sys.stderr)
        return 1

    name = os.path.basename(args.file)

    if args.command == "stats":
        stats = engine.compute_stats(matching, top=args.top)
        if args.json:
            print(json.dumps(stats.to_dict(), indent=2))
        else:
            print(render_stats(stats, name, skipped, paint))
        return 0

    if not matching:
        print("No entries match these filters.", file=sys.stderr)
        return 0

    if args.command == "show":
        shown = matching
        if args.head:
            shown = matching[: args.head]
        elif args.tail:
            shown = matching[-args.tail:]
        for entry in shown:
            print(render_entry(entry, paint))
        print(paint(f"{len(shown)} of {len(everything)} entries shown", DIM), file=sys.stderr)
        return 0

    # args.command == "top"
    print(render_top(engine.top_messages(matching, args.n), paint))
    return 0


if __name__ == "__main__":
    sys.exit(main())
