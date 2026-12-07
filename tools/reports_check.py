"""Report / sampling-event continuity checker.

Standalone (stdlib only) so it can be used by itself or reused by
``tools/analyze.py``.

Input: ``reports.csv`` with either

* a ``timestamp_iso`` column (ISO 8601, timezone required, e.g.
  ``2026-12-07T00:00:05Z``), or
* an ``epoch_s`` column (seconds, float or int).

Both absolute epoch seconds and run-relative seconds are accepted by this
module; mapping to the measurement window is the caller's job (see
``tools/analyze.py``).

One row per *sampling event* is expected (export a single entity such as
``temperature``).  When an export contains several entities per sample
(e.g. Zigbee emits 4 attribute reports per BME680 sample), rows within
``--cluster-gap`` seconds (default 2 s) are clustered into one event so a
4-row burst is not counted as 4 samples.

Validity rules (pre-registered protocol):
sampling events in the 600 s window must number 10-11 and adjacent events
must be at most 65 s apart.  Losing one event (11 -> 10) still passes;
losing two (11 -> 9) fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import Iterable, Sequence

DEFAULT_CLUSTER_GAP_S = 2.0
DEFAULT_MIN_EVENTS = 10
DEFAULT_MAX_EVENTS = 11
DEFAULT_MAX_INTERVAL_S = 65.0

_EPOCH_COLUMNS = ("epoch_s", "timestamp_s", "time_s", "epoch", "ts")
_ISO_COLUMNS = ("timestamp_iso", "timestamp", "time", "datetime", "date_time", "iso_time")
_COMMENT_PREFIXES = ("#", "//")


class ReportFormatError(ValueError):
    """Raised when ``reports.csv`` cannot be read unambiguously."""


def detect_delimiter(line: str) -> str:
    """Pick the most plausible delimiter from a CSV header/data line."""
    counts = {",": line.count(","), ";": line.count(";"), "\t": line.count("\t")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _split_fields(line: str, delimiter: str) -> list[str]:
    return [field.strip().strip('"').strip() for field in line.split(delimiter)]


def _is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def parse_timestamp(raw: str) -> float:
    """Convert an epoch-second or ISO-8601 timestamp string to epoch seconds."""
    text = str(raw).strip().strip('"').strip()
    if not text:
        raise ReportFormatError("empty timestamp cell")
    try:
        value = float(text)
    except ValueError:
        value = None
    if value is not None:
        if value != value or value in (float("inf"), float("-inf")):
            raise ReportFormatError(f"timestamp {text!r} is NaN/Inf")
        return value

    iso = text.replace("Z", "+00:00").replace("z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError as exc:
        raise ReportFormatError(
            f"timestamp {text!r} is neither epoch seconds nor ISO 8601 ({exc})"
        ) from exc
    if parsed.tzinfo is None:
        raise ReportFormatError(
            f"timestamp {text!r} has no timezone; use an offset (e.g. 'Z' or '+08:00')"
        )
    return parsed.timestamp()


def _pick_timestamp_column(header: Sequence[str], path: str) -> int:
    lowered = [name.strip().lower() for name in header]
    for candidates in (_EPOCH_COLUMNS, _ISO_COLUMNS):
        for column in candidates:
            if column in lowered:
                return lowered.index(column)
    for index, name in enumerate(lowered):
        if any(token in name for token in ("epoch", "timestamp", "time", "时间", "时刻")):
            return index
    raise ReportFormatError(
        f"{path}: no timestamp column found; expected one of {_EPOCH_COLUMNS + _ISO_COLUMNS}, "
        f"found columns {list(header)!r}"
    )


def load_report_times(path: str, delimiter: str | None = None) -> list[float]:
    """Read report timestamps (epoch seconds) from a reports CSV file."""
    times: list[float] = []
    value_index: int | None = None
    active_delimiter = delimiter
    last_line_no = 0

    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        for line_no, raw_line in enumerate(handle, 1):
            last_line_no = line_no
            line = raw_line.strip()
            if not line or line.startswith(_COMMENT_PREFIXES):
                continue
            if active_delimiter is None:
                active_delimiter = detect_delimiter(line)
            fields = _split_fields(line, active_delimiter)

            if value_index is None:
                if fields and _is_number(fields[0]) and len(fields) == 1:
                    # Header-less single numeric column: treat as epoch seconds.
                    value_index = 0
                else:
                    value_index = _pick_timestamp_column(fields, path)
                    continue  # this line was the header

            if value_index >= len(fields):
                raise ReportFormatError(
                    f"{path}:{line_no}: expected at least {value_index + 1} columns, "
                    f"found {len(fields)} ({fields!r})"
                )
            try:
                times.append(parse_timestamp(fields[value_index]))
            except ReportFormatError as exc:
                raise ReportFormatError(f"{path}:{line_no}: {exc}") from exc

    if not times:
        raise ReportFormatError(f"{path}: no report rows found (last line read: {last_line_no})")
    return times


def cluster_timestamps(
    times: Iterable[float], gap_s: float = DEFAULT_CLUSTER_GAP_S
) -> list[float]:
    """Collapse rows that belong to the same sampling event.

    Adjacent rows closer than ``gap_s`` seconds are merged and represented by
    their mean timestamp, so a 4-attribute Zigbee report burst counts once.
    Input order is preserved (the caller checks monotonicity afterwards).
    """
    values = [float(value) for value in times]
    if not values:
        return []
    if gap_s <= 0:
        return values
    events: list[float] = []
    cluster: list[float] = [values[0]]
    for value in values[1:]:
        if value - cluster[-1] <= gap_s:
            cluster.append(value)
        else:
            events.append(sum(cluster) / len(cluster))
            cluster = [value]
    events.append(sum(cluster) / len(cluster))
    return events


def interval_stats(times: Iterable[float]) -> dict:
    """Raw interval statistics for a timestamp sequence."""
    values = [float(value) for value in times]
    intervals = [later - earlier for earlier, later in zip(values, values[1:])]
    return {
        "count": len(values),
        "intervals": {
            "count": len(intervals),
            "min_s": min(intervals) if intervals else None,
            "max_s": max(intervals) if intervals else None,
            "mean_s": (sum(intervals) / len(intervals)) if intervals else None,
        },
        "monotonic": all(interval > 0.0 for interval in intervals),
        "duplicates": sum(1 for interval in intervals if interval == 0.0),
        "first_ts": values[0] if values else None,
        "last_ts": values[-1] if values else None,
    }


def event_stats(
    events: Iterable[float],
    *,
    min_events: int = DEFAULT_MIN_EVENTS,
    max_events: int = DEFAULT_MAX_EVENTS,
    max_interval_s: float = DEFAULT_MAX_INTERVAL_S,
) -> dict:
    """Evaluate the pre-registered sampling-event rules.

    Valid when the event count is within ``[min_events, max_events]`` and every
    adjacent event interval is at most ``max_interval_s``.
    """
    values = [float(value) for value in events]
    base = interval_stats(values)
    reasons: list[str] = []
    if not base["monotonic"]:
        reasons.append("not_monotonic")
    if base["count"] < min_events:
        reasons.append("too_few_events")
    if base["count"] > max_events:
        reasons.append("too_many_events")
    too_long = [
        {"index": index, "interval_s": interval}
        for index, interval in enumerate(
            later - earlier for earlier, later in zip(values, values[1:])
        )
        if interval > max_interval_s
    ]
    if too_long:
        reasons.append("interval_too_long")
    result = dict(base)
    result.update(
        {
            "min_events": min_events,
            "max_events": max_events,
            "max_interval_s": max_interval_s,
            "too_long": too_long,
            "valid": not reasons,
            "reasons": reasons,
        }
    )
    return result


def _format_stats(stats: dict, rows: int) -> str:
    count_line = (
        f"rows: {rows}  sampling events: {stats['count']}"
        f" (expected {stats['min_events']}-{stats['max_events']})"
    )
    lines = [
        count_line,
        f"event interval max: {stats['max_interval_s']:g} s allowed",
    ]
    interval = stats["intervals"]
    if interval["count"]:
        lines.append(
            "event interval min/mean/max: "
            f"{interval['min_s']:.3f} / {interval['mean_s']:.3f} / {interval['max_s']:.3f} s"
        )
    lines.append(f"monotonic: {stats['monotonic']}  duplicates: {stats['duplicates']}")
    if stats["too_long"]:
        sample = ", ".join(
            f"#{item['index']}={item['interval_s']:.3f}s" for item in stats["too_long"][:8]
        )
        lines.append(f"intervals above limit ({len(stats['too_long'])}): {sample}")
    lines.append(f"valid: {stats['valid']}")
    if stats["reasons"]:
        lines.append("reasons: " + ", ".join(stats["reasons"]))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check reports.csv continuity (sampling events, 2 s clustering).",
    )
    parser.add_argument("--reports", required=True, help="path to reports.csv")
    parser.add_argument("--delimiter", default=None, help="force CSV delimiter (default: auto)")
    parser.add_argument(
        "--window-start",
        type=float,
        default=None,
        help="restrict to the 600 s window, in seconds relative to the first report "
        "(use when the export also contains warm-up events)",
    )
    parser.add_argument(
        "--window-end",
        type=float,
        default=None,
        help="window end in seconds relative to the first report",
    )
    parser.add_argument(
        "--cluster-gap",
        type=float,
        default=DEFAULT_CLUSTER_GAP_S,
        help="rows closer than this (s) form one sampling event",
    )
    parser.add_argument("--min-events", type=int, default=DEFAULT_MIN_EVENTS)
    parser.add_argument("--max-events", type=int, default=DEFAULT_MAX_EVENTS)
    parser.add_argument("--max-interval", type=float, default=DEFAULT_MAX_INTERVAL_S)
    parser.add_argument("--json", action="store_true", help="print JSON instead of a report")
    args = parser.parse_args(argv)

    try:
        times = load_report_times(args.reports, delimiter=args.delimiter)
    except (OSError, ReportFormatError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    windowed = (args.window_start is None) != (args.window_end is None)
    if windowed:
        print(
            "error: pass both --window-start and --window-end, or neither",
            file=sys.stderr,
        )
        return 2

    if args.window_start is not None and args.window_end is not None:
        if args.window_end <= args.window_start:
            print("error: --window-end must be greater than --window-start", file=sys.stderr)
            return 2
        origin = times[0]
        rows = [
            value
            for value in times
            if args.window_start - 1e-6 <= value - origin <= args.window_end + 1e-6
        ]
    else:
        # No window given: the file is assumed to hold exactly the 600 s
        # window, so the 10-11 event gate still applies (a 9-event export is
        # invalid on its own, no arguments needed).
        rows = times

    events = cluster_timestamps(rows, gap_s=args.cluster_gap)
    stats = event_stats(
        events,
        min_events=args.min_events,
        max_events=args.max_events,
        max_interval_s=args.max_interval,
    )
    if args.json:
        payload = {"rows": len(times), "rows_in_window": len(rows), "events": events, "stats": stats}
        print(json.dumps(payload, indent=2))
    else:
        print(_format_stats(stats, len(rows)))
    return 0 if stats["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())