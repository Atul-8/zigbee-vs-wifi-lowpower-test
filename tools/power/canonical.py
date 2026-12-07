"""Canonical power-sample CSV format and ingestion helpers.

Canonical format (one run directory)::

    samples.csv      # header: time_s,voltage_v,current_a
    meta.json        # optional run metadata (variant, window, meter, ...)
    reports.csv      # optional per-report timestamps

Only the three canonical columns are required; their order may differ but
the header names must be present.  Times are seconds relative to the start
of the recording (the first input row is mapped to ``0.0`` unless
``--no-normalize`` is given).

The ingestion CLI maps arbitrary meter exports (comma / semicolon / tab
separated, comment lines, any unit) onto this format in a single streaming
pass, so a 10 kHz x 600 s capture (~6e6 rows) stays memory-bounded::

    python -m tools.power.canonical --in raw.csv --out samples.csv \
        --time-col "Time (ms)" --voltage-col Voltage --current-col Current \
        --time-unit ms --current-unit uA --voltage-unit V

Missing/NaN cells, non-numeric cells, short rows and non-monotonic
timestamps are hard errors (never silently replaced by zeros).  A sidecar
``<outstem>.ingest.json`` records provenance (source, columns, units, row
count, dt statistics, warnings); it never overwrites a run ``meta.json``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone
from typing import Iterator, Sequence

CANONICAL_COLUMNS = ("time_s", "voltage_v", "current_a")
INGEST_SCHEMA = "power-ingest/1"

TIME_SCALES = {
    "s": 1.0,
    "ms": 1e-3,
    "us": 1e-6,
    "µs": 1e-6,
    "μs": 1e-6,
    "ns": 1e-9,
}
VOLTAGE_SCALES = {"V": 1.0, "mV": 1e-3, "uV": 1e-6, "µV": 1e-6, "μV": 1e-6}
CURRENT_SCALES = {
    "A": 1.0,
    "mA": 1e-3,
    "uA": 1e-6,
    "µA": 1e-6,
    "μA": 1e-6,
    "nA": 1e-9,
}

_MISSING_TOKENS = {"", "-", "--", "na", "n/a", "null", "none", "?", "nil"}
_COMMENT_PREFIXES = ("#", "//")
_DELIMITERS = (",", ";", "\t")
_ROLE_DEFAULTS = {"time": 0, "voltage": 1, "current": 2}


class IngestError(ValueError):
    """Raised for any problem that would otherwise silently corrupt data."""


class CanonicalFormatError(ValueError):
    """Raised when a canonical samples.csv cannot be read."""


def detect_delimiter(line: str) -> str:
    """Pick the most plausible delimiter from a header/data line."""
    counts = {delimiter: line.count(delimiter) for delimiter in _DELIMITERS}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def _normalize_unit(unit: str) -> str:
    return str(unit).strip().replace("µ", "u").replace("μ", "u")


def _scale_for(unit: str, table: dict[str, float], kind: str) -> float:
    normalized = _normalize_unit(unit)
    normalized_table = {_normalize_unit(key): value for key, value in table.items()}
    if normalized in normalized_table:
        return normalized_table[normalized]
    lowered = {key.lower(): value for key, value in normalized_table.items()}
    if normalized.lower() in lowered:
        return lowered[normalized.lower()]
    raise IngestError(
        f"unsupported {kind} unit {unit!r}; supported: {sorted(set(table))}"
    )


def _split_fields(line: str, delimiter: str) -> list[str]:
    return [field.strip().strip('"').strip() for field in line.split(delimiter)]


def scale_for_unit(unit: str, role: str) -> float:
    """Return the SI factor for a unit of ``role`` ('time', 'voltage', 'current')."""
    tables = {"time": TIME_SCALES, "voltage": VOLTAGE_SCALES, "current": CURRENT_SCALES}
    if role not in tables:
        raise IngestError(f"unknown unit role {role!r}")
    return _scale_for(unit, tables[role], role)


def _spec_is_index(spec: str | None) -> bool:
    return spec is not None and str(spec).strip().lstrip("+-").isdigit()


def _resolve_column(spec: str | None, header: list[str] | None, role: str) -> int:
    """Map a CLI column spec (index or header name) to a zero-based index."""
    if spec is None:
        return _ROLE_DEFAULTS[role]
    text = str(spec).strip()
    if _spec_is_index(text):
        index = int(text)
        if index < 0:
            raise IngestError(f"--{role}-col index must be >= 0 (got {index})")
        return index
    if header is None:
        raise IngestError(
            f"--{role}-col {spec!r} is a column name but the input has no header row; "
            "pass a zero-based index instead"
        )
    lowered = [name.strip().lower() for name in header]
    if text.lower() in lowered:
        return lowered.index(text.lower())
    raise IngestError(f"--{role}-col {spec!r} not found; available columns: {header!r}")


def resolve_columns(
    header: list[str] | None,
    *,
    time_col: str | None = None,
    voltage_col: str | None = None,
    current_col: str | None = None,
) -> dict[str, int]:
    """Resolve the three role indices from header names or explicit indices."""
    return {
        "time": _resolve_column(time_col, header, "time"),
        "voltage": _resolve_column(voltage_col, header, "voltage"),
        "current": _resolve_column(current_col, header, "current"),
    }


def looks_like_header(
    fields: list[str],
    *,
    time_col: str | None = None,
    voltage_col: str | None = None,
    current_col: str | None = None,
) -> bool:
    """Heuristically decide whether the first non-comment line is a header."""
    specs = {"time": time_col, "voltage": voltage_col, "current": current_col}
    if any(spec is not None and not _spec_is_index(spec) for spec in specs.values()):
        return True
    positions = [int(spec) for spec in specs.values() if _spec_is_index(spec)] or [0, 1, 2]
    present = [position for position in positions if position < len(fields)]
    if not present:
        return True
    return not all(is_number(fields[position]) for position in present)


def _parse_value(
    raw: str,
    *,
    path: str,
    line_no: int,
    column: str,
    index: int,
    scale: float,
) -> float:
    text = str(raw).strip().strip('"').strip()
    if text.lower() in _MISSING_TOKENS:
        raise IngestError(
            f"{path}:{line_no}: {column} (column {index}) is missing/blank "
            f"({raw!r}); refusing to substitute zero"
        )
    try:
        value = float(text)
    except ValueError as exc:
        raise IngestError(
            f"{path}:{line_no}: {column} (column {index}) is not numeric: {raw!r}"
        ) from exc
    if not math.isfinite(value):
        raise IngestError(
            f"{path}:{line_no}: {column} (column {index}) is NaN/Inf: {raw!r}; "
            "refusing to substitute zero"
        )
    return value * scale


def ingest(
    input_path: str,
    output_path: str,
    *,
    time_col: str | None = None,
    voltage_col: str | None = None,
    current_col: str | None = None,
    time_unit: str = "s",
    voltage_unit: str = "V",
    current_unit: str = "A",
    delimiter: str | None = None,
    normalize_time: bool = True,
    meta_path: str | None = None,
    write_meta: bool = True,
) -> dict:
    """Stream ``input_path`` into the canonical CSV format.

    ``time_col``/``voltage_col``/``current_col`` accept a header name or a
    zero-based index.  Returns a summary dict (also written to the sidecar
    meta file when ``write_meta`` is true).
    """
    time_scale = _scale_for(time_unit, TIME_SCALES, "time")
    voltage_scale = _scale_for(voltage_unit, VOLTAGE_SCALES, "voltage")
    current_scale = _scale_for(current_unit, CURRENT_SCALES, "current")

    if delimiter is not None and delimiter not in _DELIMITERS:
        raise IngestError(f"unsupported delimiter {delimiter!r}; use ',', ';' or a tab")

    header: list[str] | None = None
    indices: dict[str, int] | None = None
    active_delimiter = delimiter

    rows = 0
    last_t_raw: float | None = None
    t0_raw: float | None = None
    dt_min = math.inf
    dt_max = 0.0
    t_out_min = math.inf
    t_out_max = -math.inf
    warnings: list[str] = []

    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)

    with open(input_path, "r", encoding="utf-8-sig", newline="") as source, open(
        output_path, "w", encoding="utf-8", newline=""
    ) as sink:
        sink.write(",".join(CANONICAL_COLUMNS) + "\n")
        buffer: list[str] = []

        def flush() -> None:
            if buffer:
                sink.write("\n".join(buffer) + "\n")
                buffer.clear()

        for line_no, raw_line in enumerate(source, 1):
            line = raw_line.strip()
            if not line or line.startswith(_COMMENT_PREFIXES):
                continue
            if active_delimiter is None:
                active_delimiter = detect_delimiter(line)
            fields = _split_fields(line, active_delimiter)

            if indices is None:
                if looks_like_header(
                    fields,
                    time_col=time_col,
                    voltage_col=voltage_col,
                    current_col=current_col,
                ):
                    header = fields
                    indices = resolve_columns(
                        header,
                        time_col=time_col,
                        voltage_col=voltage_col,
                        current_col=current_col,
                    )
                    continue
                indices = resolve_columns(
                    None,
                    time_col=time_col,
                    voltage_col=voltage_col,
                    current_col=current_col,
                )

            max_index = max(indices.values())
            if len(fields) <= max_index:
                raise IngestError(
                    f"{input_path}:{line_no}: expected at least {max_index + 1} columns, "
                    f"found {len(fields)}: {fields!r}"
                )

            t_raw = _parse_value(
                fields[indices["time"]],
                path=input_path,
                line_no=line_no,
                column="time",
                index=indices["time"],
                scale=time_scale,
            )
            voltage = _parse_value(
                fields[indices["voltage"]],
                path=input_path,
                line_no=line_no,
                column="voltage",
                index=indices["voltage"],
                scale=voltage_scale,
            )
            current = _parse_value(
                fields[indices["current"]],
                path=input_path,
                line_no=line_no,
                column="current",
                index=indices["current"],
                scale=current_scale,
            )
            if last_t_raw is not None:
                step = t_raw - last_t_raw
                if step <= 0.0:
                    raise IngestError(
                        f"{input_path}:{line_no}: time is not strictly increasing "
                        f"({t_raw!r} <= previous {last_t_raw!r}); check --time-unit "
                        "and sort the export"
                    )
                dt_min = min(dt_min, step)
                dt_max = max(dt_max, step)
            last_t_raw = t_raw
            if t0_raw is None:
                t0_raw = t_raw
            t_out = (t_raw - t0_raw) if normalize_time else t_raw
            t_out_min = min(t_out_min, t_out)
            t_out_max = max(t_out_max, t_out)
            rows += 1
            buffer.append(f"{t_out:.6f},{voltage:.6f},{current:.9f}")
            if len(buffer) >= 8192:
                flush()
        flush()

    if rows == 0:
        raise IngestError(f"{input_path}: no data rows found")
    if dt_min is math.inf:
        dt_min = 0.0
        dt_max = 0.0
        warnings.append("single data row: no time step available")

    summary = {
        "schema": INGEST_SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": {
            "path": os.path.basename(input_path),
            "delimiter": active_delimiter,
            "columns": list(header) if header is not None else [],
            "column_indices": indices,
            "units": {"time": time_unit, "voltage": voltage_unit, "current": current_unit},
        },
        "output": {"path": os.path.basename(output_path), "columns": list(CANONICAL_COLUMNS)},
        "rows": rows,
        "time": {
            "normalized": bool(normalize_time),
            "t0_input": t0_raw,
            "start_s": t_out_min,
            "end_s": t_out_max,
            "dt_min_s": dt_min,
            "dt_max_s": dt_max,
            "dt_mean_s": (t_out_max - t_out_min) / (rows - 1) if rows > 1 else 0.0,
            "estimated_rate_hz": (
                (rows - 1) / (t_out_max - t_out_min)
                if rows > 1 and t_out_max > t_out_min
                else None
            ),
        },
        "warnings": warnings,
    }

    if write_meta:
        target = meta_path
        if target is None:
            stem = os.path.splitext(os.path.abspath(output_path))[0]
            target = f"{stem}.ingest.json"
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    return summary


def load_ingest_meta(samples_path: str) -> dict | None:
    """Load the ``<stem>.ingest.json`` sidecar produced by :func:`ingest`."""
    stem = os.path.splitext(os.path.abspath(samples_path))[0]
    candidate = f"{stem}.ingest.json"
    if not os.path.exists(candidate):
        return None
    with open(candidate, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _read_canonical_header(path: str, handle) -> dict[str, int]:
    for raw_line in handle:
        line = raw_line.strip()
        if not line or line.startswith(_COMMENT_PREFIXES):
            continue
        names = [name.strip().lower() for name in line.split(",")]
        missing = [name for name in CANONICAL_COLUMNS if name not in names]
        if missing:
            raise CanonicalFormatError(
                f"{path}: header {line!r} is missing canonical column(s) {missing}; "
                f"expected header {','.join(CANONICAL_COLUMNS)}"
            )
        return {name: names.index(name) for name in CANONICAL_COLUMNS}
    raise CanonicalFormatError(f"{path}: no header row found")


def iter_canonical(path: str, *, strict: bool = True) -> Iterator[tuple[float, float, float]]:
    """Yield ``(time_s, voltage_v, current_a)`` rows from a canonical CSV."""
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        indices = _read_canonical_header(path, handle)
        previous_time: float | None = None
        for line_no, raw_line in enumerate(handle, 1):
            line = raw_line.strip()
            if not line or line.startswith(_COMMENT_PREFIXES):
                continue
            fields = line.split(",")
            try:
                time_s = float(fields[indices["time_s"]])
                voltage_v = float(fields[indices["voltage_v"]])
                current_a = float(fields[indices["current_a"]])
            except (IndexError, ValueError) as exc:
                raise CanonicalFormatError(
                    f"{path}:{line_no}: cannot parse canonical row {line!r} ({exc})"
                ) from exc
            if strict:
                if previous_time is not None and time_s <= previous_time:
                    raise CanonicalFormatError(
                        f"{path}:{line_no}: time is not strictly increasing "
                        f"({time_s} <= {previous_time})"
                    )
                if not (
                    math.isfinite(time_s)
                    and math.isfinite(voltage_v)
                    and math.isfinite(current_a)
                ):
                    raise CanonicalFormatError(
                        f"{path}:{line_no}: non-finite value in canonical row {line!r}"
                    )
            previous_time = time_s
            yield time_s, voltage_v, current_a


def last_timestamp(path: str) -> float:
    """Return the timestamp of the last canonical data row (cheap tail scan)."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()
        chunk = 65536
        data = b""
        while position > 0:
            step = min(chunk, position)
            position -= step
            handle.seek(position)
            data = handle.read(step) + data
            for line in reversed(data.splitlines()):
                text = line.decode("utf-8", errors="replace").strip()
                if not text or text.startswith(_COMMENT_PREFIXES):
                    continue
                fields = text.split(",")
                if len(fields) < 3:
                    continue
                try:
                    return float(fields[0])
                except ValueError:
                    continue
    raise CanonicalFormatError(f"{path}: no data row found")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.power.canonical",
        description="Convert a meter CSV export into the canonical power-sample CSV.",
    )
    parser.add_argument("--in", dest="input_path", required=True, help="raw meter CSV")
    parser.add_argument("--out", dest="output_path", required=True, help="canonical samples.csv")
    parser.add_argument("--time-col", default=None, help="time column name or index (default 0)")
    parser.add_argument(
        "--voltage-col", default=None, help="voltage column name or index (default 1)"
    )
    parser.add_argument(
        "--current-col", default=None, help="current column name or index (default 2)"
    )
    parser.add_argument("--time-unit", default="s", choices=sorted(TIME_SCALES))
    parser.add_argument("--voltage-unit", default="V", choices=sorted(VOLTAGE_SCALES))
    parser.add_argument("--current-unit", default="A", choices=sorted(CURRENT_SCALES))
    parser.add_argument("--delimiter", default=None, help="force delimiter: ',' ';' or a tab")
    parser.add_argument("--no-normalize", action="store_true", help="keep the raw time origin")
    parser.add_argument(
        "--meta-out", default=None, help="sidecar meta path (default <stem>.ingest.json)"
    )
    parser.add_argument("--no-meta", action="store_true", help="do not write the sidecar meta")
    args = parser.parse_args(argv)

    try:
        summary = ingest(
            args.input_path,
            args.output_path,
            time_col=args.time_col,
            voltage_col=args.voltage_col,
            current_col=args.current_col,
            time_unit=args.time_unit,
            voltage_unit=args.voltage_unit,
            current_unit=args.current_unit,
            delimiter=args.delimiter,
            normalize_time=not args.no_normalize,
            meta_path=args.meta_out,
            write_meta=not args.no_meta,
        )
    except (OSError, IngestError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    time_info = summary["time"]
    print(
        f"wrote {summary['output']['path']}: {summary['rows']} rows, "
        f"{time_info['start_s']:.3f}..{time_info['end_s']:.3f} s"
    )
    if time_info["estimated_rate_hz"]:
        print(
            f"dt min/mean/max: {time_info['dt_min_s']:.6g} / {time_info['dt_mean_s']:.6g} / "
            f"{time_info['dt_max_s']:.6g} s  (~{time_info['estimated_rate_hz']:.4g} Hz)"
        )
    for warning in summary["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())