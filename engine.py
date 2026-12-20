"""Core logic for Log Analyzer: parsing, filtering and statistics.

Only the Python standard library is used. Nothing in this module prints or
reads from the terminal, so everything here is easy to test.

Supported line format (the level may also be written in brackets, the time
may use ``T`` instead of a space and may have milliseconds)::

    2026-12-19 14:32:01 ERROR app.db: Query timed out after 5000 ms

The ``source:`` part is optional. Lines that do not start with a timestamp
and a known level (for example a stack trace) are attached to the entry
above them.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Pattern, Sequence, Set, Tuple

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LEVEL_RANK = {name: rank for rank, name in enumerate(LEVELS)}

_ALIASES = {
    "WARN": "WARNING",
    "ERR": "ERROR",
    "FATAL": "CRITICAL",
    "CRIT": "CRITICAL",
}

_LINE_RE = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(?:[.,]\d+)?"
    r"\s+\[?(?P<level>[A-Za-z]+)\]?"
    r"(?:\s+(?:(?P<source>[\w.\-]+):\s+)?(?P<msg>.*))?$"
)

_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


@dataclass
class Entry:
    """One log entry. ``message`` may hold several lines (a stack trace)."""

    line_no: int
    timestamp: datetime
    level: str
    source: Optional[str]
    message: str

    @property
    def headline(self) -> str:
        """The first line of the message."""
        return self.message.split("\n", 1)[0]


@dataclass
class Stats:
    """Summary of a list of entries."""

    total: int
    by_level: Dict[str, int]
    by_hour: Dict[int, int]
    top_sources: List[Tuple[str, int]]
    first: Optional[datetime]
    last: Optional[datetime]

    @property
    def problem_count(self) -> int:
        return self.by_level.get("ERROR", 0) + self.by_level.get("CRITICAL", 0)

    @property
    def error_rate(self) -> float:
        """Percentage of entries that are ERROR or CRITICAL."""
        if self.total == 0:
            return 0.0
        return 100.0 * self.problem_count / self.total

    @property
    def peak_hour(self) -> Optional[int]:
        if self.total == 0:
            return None
        return max(self.by_hour, key=lambda hour: (self.by_hour[hour], -hour))

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "first": self.first.isoformat(sep=" ") if self.first else None,
            "last": self.last.isoformat(sep=" ") if self.last else None,
            "error_rate": round(self.error_rate, 2),
            "by_level": self.by_level,
            "by_hour": {f"{hour:02d}": n for hour, n in self.by_hour.items()},
            "top_sources": [{"source": s, "count": n} for s, n in self.top_sources],
        }


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

def normalize_level(text: str) -> Optional[str]:
    """Return the canonical level name, or None if ``text`` is not a level."""
    name = text.strip().upper()
    name = _ALIASES.get(name, name)
    return name if name in LEVEL_RANK else None


def parse_line(line: str, line_no: int = 0) -> Optional[Entry]:
    """Parse one line. Returns None if it does not start a new entry."""
    match = _LINE_RE.match(line.rstrip("\r\n"))
    if not match:
        return None
    level = normalize_level(match.group("level"))
    if level is None:
        return None
    try:
        timestamp = datetime.strptime(match.group("ts").replace("T", " "), _DATETIME_FORMATS[0])
    except ValueError:
        return None
    return Entry(
        line_no=line_no,
        timestamp=timestamp,
        level=level,
        source=match.group("source"),
        message=(match.group("msg") or "").rstrip(),
    )


def parse_lines(lines: Iterable[str]) -> Tuple[List[Entry], int]:
    """Parse many lines.

    Returns ``(entries, skipped)``. Lines that do not start an entry are
    added to the previous entry; ``skipped`` counts the ones that came
    before any entry and so could not be attached anywhere.
    """
    entries: List[Entry] = []
    skipped = 0
    for line_no, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r\n")
        entry = parse_line(line, line_no)
        if entry is not None:
            entries.append(entry)
        elif line.strip():
            if entries:
                entries[-1].message += "\n" + line.rstrip()
            else:
                skipped += 1
    return entries, skipped


def read_log(path: str, encoding: str = "utf-8") -> Tuple[List[Entry], int]:
    """Read and parse a log file. Bad bytes are replaced, not fatal."""
    with open(path, "r", encoding=encoding, errors="replace") as handle:
        return parse_lines(handle)


def parse_datetime(text: str) -> datetime:
    """Parse ``YYYY-MM-DD``, ``YYYY-MM-DD HH:MM`` or ``YYYY-MM-DD HH:MM:SS``."""
    cleaned = text.strip().replace("T", " ")
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    raise ValueError(
        f"invalid date/time {text!r} (use YYYY-MM-DD, YYYY-MM-DD HH:MM or YYYY-MM-DD HH:MM:SS)"
    )


def parse_levels(text: str) -> Set[str]:
    """Parse a comma-separated list such as ``"error,warn"``."""
    result: Set[str] = set()
    for part in text.split(","):
        if not part.strip():
            continue
        level = normalize_level(part)
        if level is None:
            raise ValueError(f"unknown level {part.strip()!r} (choose from {', '.join(LEVELS)})")
        result.add(level)
    if not result:
        raise ValueError("no levels given")
    return result


def compile_pattern(text: str, ignore_case: bool = True) -> Pattern[str]:
    """Compile a regular expression with a friendly error message."""
    try:
        return re.compile(text, re.IGNORECASE if ignore_case else 0)
    except re.error as error:
        raise ValueError(f"invalid regular expression {text!r}: {error}") from None


# --------------------------------------------------------------------------
# Filtering
# --------------------------------------------------------------------------

def filter_entries(
    entries: Sequence[Entry],
    levels: Optional[Set[str]] = None,
    min_level: Optional[str] = None,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    contains: Optional[str] = None,
    regex: Optional[Pattern[str]] = None,
    ignore_case: bool = True,
) -> List[Entry]:
    """Return the entries that match every given condition."""
    needle = contains if (contains is None or not ignore_case) else contains.lower()
    min_rank = LEVEL_RANK[min_level] if min_level else None

    result: List[Entry] = []
    for entry in entries:
        if levels is not None and entry.level not in levels:
            continue
        if min_rank is not None and LEVEL_RANK[entry.level] < min_rank:
            continue
        if since is not None and entry.timestamp < since:
            continue
        if until is not None and entry.timestamp > until:
            continue
        if needle is not None:
            haystack = entry.message if not ignore_case else entry.message.lower()
            if needle not in haystack:
                continue
        if regex is not None and not regex.search(entry.message):
            continue
        result.append(entry)
    return result


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_HEX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def normalize_message(message: str) -> str:
    """Replace the variable parts of a message so repeats can be counted.

    ``"Query timed out after 5003 ms"`` becomes
    ``"Query timed out after <n> ms"``.
    """
    text = message.split("\n", 1)[0].strip()
    text = _IP_RE.sub("<ip>", text)
    text = _HEX_RE.sub("<hex>", text)
    return _NUMBER_RE.sub("<n>", text)


def top_messages(entries: Iterable[Entry], limit: int = 5) -> List[Tuple[str, int]]:
    """The most common messages (numbers and IPs ignored), most common first."""
    counter = Counter(normalize_message(entry.message) for entry in entries)
    return sorted(counter.items(), key=lambda item: (-item[1], item[0]))[:limit]


def compute_stats(entries: Sequence[Entry], top: int = 5) -> Stats:
    """Count entries by level, hour of day and source."""
    by_level = {level: 0 for level in LEVELS}
    by_hour = {hour: 0 for hour in range(24)}
    sources: Counter = Counter()

    for entry in entries:
        by_level[entry.level] += 1
        by_hour[entry.timestamp.hour] += 1
        if entry.source:
            sources[entry.source] += 1

    top_sources = sorted(sources.items(), key=lambda item: (-item[1], item[0]))[:top]
    return Stats(
        total=len(entries),
        by_level=by_level,
        by_hour=by_hour,
        top_sources=top_sources,
        first=min((e.timestamp for e in entries), default=None),
        last=max((e.timestamp for e in entries), default=None),
    )
