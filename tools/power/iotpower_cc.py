"""LuatOS IoT Power CC CSV adapter.

The CC PC client exports a CSV table; depending on the export path the file
either holds raw 10 kHz samples or **1 Hz aggregated** values.  This adapter
detects the time step, maps the (Chinese or English) column names, parses
cells that carry units (``123.4 mA``, ``3.30 V``), and writes the canonical
``time_s,voltage_v,current_a`` CSV.

Hard limit, recorded in the sidecar meta and printed on every run: 1 Hz
aggregated data under-reports peaks (a 20 ms radio burst is smeared over a
whole second) and cannot resolve uA-level sleep current.  Use CC data only
as a mA-level cross-check; PPK2 or INA228 is required for the low-power
variants.

Usage::

    python -m tools.power.iotpower_cc --in cc_export.csv --out samples.csv \
        --supply-v 3.0
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from typing import Sequence

from tools.power import canonical

METER_KEY = "iotpower_cc"
METER_NOTE = (
    "LuatOS IoT Power CC: 1 Hz aggregated export is mA level only - peaks are "
    "under-reported and uA sleep current cannot be resolved"
)
OTHER_UNITS_NOTE = (
    "peak under-reporting and uA resolution limits apply to 1 Hz aggregated exports; "
    "raw 10 kHz exports do not have this limitation but are still bound by the meter range"
)

_ROLE_ALIASES = {
    "time": ("time", "timestamp", "时刻", "时间", "秒"),
    "voltage": ("voltage", "volt", "电压", "v"),
    "current": ("current", "amp", "amps", "电流", "i"),
}
_HEADER_UNIT_PATTERNS = {
    "time": re.compile(r"(?<![a-z])(n|u|µ|μ|m)?s(?![a-z])", re.IGNORECASE),
    "voltage": re.compile(r"(?<![a-z])(n|u|µ|μ|m)?v(?![a-z])", re.IGNORECASE),
    "current": re.compile(r"(?<![a-z])(n|u|µ|μ|m)?a(?![a-z])", re.IGNORECASE),
}
_CELL_PATTERN = re.compile(
    r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Zµμ%/]*)\s*$"
)
_DEFAULT_UNITS = {"time": "s", "voltage": "V", "current": "A"}


class IoTPowerError(ValueError):
    """Raised when a CC export cannot be converted unambiguously."""


def _strip_units(name: str) -> str:
    text = re.sub(r"[\(（\[【].*?[\)）\]】]", "", name)
    text = text.strip().lower()
    text = re.sub(r"[\s_\-]+", " ", text)
    return text.strip()


def normalize_header_name(name: str) -> str:
    text = _strip_units(name)
    # Drop a trailing unit token such as "current_ma" / "time ms".
    text = re.sub(r"\s*(n|u|µ|μ|m)?(a|v|s)$", "", text)
    return text.strip()


def detect_columns(header: Sequence[str]) -> dict[str, int | None]:
    """Best-effort mapping of the three canonical roles onto header columns."""
    normalized = [normalize_header_name(name) for name in header]
    result: dict[str, int | None] = {"time": None, "voltage": None, "current": None}
    for role, aliases in _ROLE_ALIASES.items():
        for index, name in enumerate(normalized):
            if name in aliases:
                result[role] = index
                break
        if result[role] is None:
            for index, name in enumerate(normalized):
                if any(alias in name for alias in aliases if len(alias) > 1):
                    result[role] = index
                    break
    return result


def header_unit(name: str, role: str) -> str | None:
    """Extract a unit hint such as ``mA`` / ``mV`` / ``ms`` from a header cell."""
    match = _HEADER_UNIT_PATTERNS[role].search(name)
    if not match:
        return None
    prefix = match.group(1) or ""
    base = {"time": "s", "voltage": "V", "current": "A"}[role]
    return f"{prefix}{base}"


def _unit_scale(unit: str | None, role: str) -> float:
    if unit is None:
        return 1.0
    return canonical.scale_for_unit(unit, role)


def parse_cell(raw: str) -> tuple[float, str | None]:
    """Parse ``12.3`` / ``12.3 mA`` / ``3,30 V``-style cells into (value, unit)."""
    text = str(raw).strip().strip('"').strip()
    if text.lower() in ("", "-", "--", "na", "n/a", "null"):
        raise IoTPowerError(f"missing value {raw!r}")
    match = _CELL_PATTERN.match(text)
    if not match:
        raise IoTPowerError(f"cannot parse cell {raw!r} as a number with an optional unit")
    value = float(match.group(1))
    if not math.isfinite(value):
        raise IoTPowerError(f"cell {raw!r} is NaN/Inf; refusing to substitute zero")
    unit = match.group(2) or None
    if unit is not None:
        # Ignore a trailing '%' or other non-unit noise.
        unit = unit.strip()
        if unit in ("%", "/"):
            unit = None
        elif unit.lower() in {"ma", "ua", "a", "mv", "v", "ms", "us", "s", "µa", "μa"}:
            unit = unit
        else:
            raise IoTPowerError(f"unsupported unit {unit!r} in cell {raw!r}")
    return value, unit


def convert(
    input_path: str,
    output_path: str,
    *,
    time_col: str | None = None,
    voltage_col: str | None = None,
    current_col: str | None = None,
    time_unit: str | None = None,
    voltage_unit: str | None = None,
    current_unit: str | None = None,
    supply_v: float | None = None,
    delimiter: str | None = None,
    meta_path: str | None = None,
) -> dict:
    """Convert a CC CSV export into the canonical CSV + ingest sidecar."""
    warnings: list[str] = []
    rows = 0
    t0_raw: float | None = None
    last_t_raw: float | None = None
    dt_min = math.inf
    dt_max = 0.0
    dt_sum = 0.0
    near_one_second = 0
    steps = 0
    voltage_nominal = supply_v is not None

    active_delimiter = delimiter
    columns: list[str] = []
    indices: dict[str, int] = {}
    units_used: dict[str, str | None] = {}
    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)

    with open(input_path, "r", encoding="utf-8-sig", newline="") as source, open(
        output_path, "w", encoding="utf-8", newline=""
    ) as sink:
        sink.write("time_s,voltage_v,current_a\n")
        buffer: list[str] = []
        header_seen = False
        for line_no, raw_line in enumerate(source, 1):
            line = raw_line.strip()
            if not line or line.startswith(("#", "//")):
                continue
            if active_delimiter is None:
                active_delimiter = canonical.detect_delimiter(line)
            fields = [field.strip().strip('"').strip() for field in line.split(active_delimiter)]

            if not header_seen:
                header_seen = True
                columns = fields
                detected = detect_columns(fields)
                overrides = {
                    "time": time_col,
                    "voltage": voltage_col,
                    "current": current_col,
                }
                for role in ("time", "voltage", "current"):
                    override = overrides[role]
                    if override is not None:
                        if override.strip().lstrip("+-").isdigit():
                            index = int(override)
                        else:
                            lowered = [name.strip().lower() for name in columns]
                            if override.strip().lower() not in lowered:
                                raise IoTPowerError(
                                    f"--{role}-col {override!r} not found; columns: {columns!r}"
                                )
                            index = lowered.index(override.strip().lower())
                    else:
                        index = detected[role]
                    if index is None:
                        if role == "voltage" and supply_v is not None:
                            indices[role] = -1
                            continue
                        raise IoTPowerError(
                            f"cannot identify the {role} column in header {columns!r}; "
                            f"pass --{role}-col (name or index)"
                            + (" or --supply-v" if role == "voltage" else "")
                        )
                    indices[role] = index

                for role in ("time", "voltage", "current"):
                    explicit = {"time": time_unit, "voltage": voltage_unit, "current": current_unit}[role]
                    if explicit is not None:
                        units_used[role] = explicit
                        continue
                    index = indices[role]
                    if index >= 0:
                        units_used[role] = header_unit(columns[index], role) or _DEFAULT_UNITS[role]
                    else:
                        units_used[role] = _DEFAULT_UNITS[role]
                if voltage_nominal:
                    warnings.append(
                        f"voltage column absent; using --supply-v {supply_v} V as a constant "
                        "nominal voltage (energy then tracks current only)"
                    )
                continue

            if indices["voltage"] >= 0 and indices["voltage"] >= len(fields):
                raise IoTPowerError(
                    f"{input_path}:{line_no}: expected at least {indices['voltage'] + 1} columns, "
                    f"found {len(fields)}"
                )
            try:
                time_value, time_cell_unit = parse_cell(fields[indices["time"]])
                current_value, current_cell_unit = parse_cell(fields[indices["current"]])
                if indices["voltage"] >= 0:
                    voltage_value, voltage_cell_unit = parse_cell(fields[indices["voltage"]])
                else:
                    voltage_value, voltage_cell_unit = float(supply_v), None
            except (IndexError, IoTPowerError, TypeError, ValueError) as exc:
                raise IoTPowerError(f"{input_path}:{line_no}: {exc}") from exc

            time_scale = _unit_scale(time_cell_unit or units_used["time"], "time")
            current_scale = _unit_scale(current_cell_unit or units_used["current"], "current")
            voltage_scale = _unit_scale(voltage_cell_unit or units_used["voltage"], "voltage")
            t_raw = time_value * time_scale
            current_value *= current_scale
            voltage_value *= voltage_scale

            if last_t_raw is not None:
                step = t_raw - last_t_raw
                if step <= 0.0:
                    raise IoTPowerError(
                        f"{input_path}:{line_no}: time is not strictly increasing "
                        f"({t_raw!r} <= {last_t_raw!r})"
                    )
                dt_min = min(dt_min, step)
                dt_max = max(dt_max, step)
                dt_sum += step
                steps += 1
                if 0.9 <= step <= 1.1:
                    near_one_second += 1
            last_t_raw = t_raw
            if t0_raw is None:
                t0_raw = t_raw
            rows += 1
            buffer.append(f"{t_raw - t0_raw:.6f},{voltage_value:.6f},{current_value:.9f}")
            if len(buffer) >= 8192:
                sink.write("\n".join(buffer) + "\n")
                buffer.clear()
        if buffer:
            sink.write("\n".join(buffer) + "\n")

    if rows == 0:
        raise IoTPowerError(f"{input_path}: no data rows found")
    if rows == 1:
        raise IoTPowerError(f"{input_path}: only one data row; need at least two")

    mean_dt = dt_sum / steps if steps else 0.0
    aggregation = "unknown"
    if steps and near_one_second / steps >= 0.9:
        aggregation = "1hz"
        warnings.append(
            "1 Hz aggregated export detected: peaks are smeared/under-reported and uA-level "
            "sleep current cannot be resolved; use this data only for mA-level cross-checks"
        )
    elif mean_dt < 0.25:
        aggregation = "subsecond"
        warnings.append(
            "sub-second export detected; confirm in the CC client that the raw waveform was "
            "exported (1 Hz aggregation is the default summary view)"
        )
    if dt_max > max(2.0, 10 * mean_dt):
        warnings.append(f"gap detected: max time step {dt_max:.3f} s")

    output_name = os.path.basename(output_path)
    summary = {
        "schema": canonical.INGEST_SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meter": METER_KEY,
        "meter_note": METER_NOTE,
        "aggregation": aggregation,
        "resolution_note": OTHER_UNITS_NOTE,
        "source": {
            "path": os.path.basename(input_path),
            "delimiter": active_delimiter,
            "columns": columns,
            "column_indices": indices,
            "units": units_used,
            "supply_v": supply_v,
        },
        "output": {"path": output_name, "columns": list(canonical.CANONICAL_COLUMNS)},
        "rows": rows,
        "time": {
            "normalized": True,
            "t0_input": t0_raw,
            "start_s": 0.0,
            "end_s": (last_t_raw - t0_raw) if last_t_raw is not None else 0.0,
            "dt_min_s": dt_min,
            "dt_max_s": dt_max,
            "dt_mean_s": mean_dt,
            "estimated_rate_hz": 1.0 / mean_dt if mean_dt > 0 else None,
        },
        "warnings": warnings,
    }
    target = meta_path or f"{os.path.splitext(os.path.abspath(output_path))[0]}.ingest.json"
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.power.iotpower_cc",
        description="Convert a LuatOS IoT Power CC CSV export to the canonical CSV.",
    )
    parser.add_argument("--in", dest="input_path", required=True, help="CC CSV export")
    parser.add_argument("--out", dest="output_path", required=True, help="canonical samples.csv")
    parser.add_argument("--time-col", default=None)
    parser.add_argument("--voltage-col", default=None)
    parser.add_argument("--current-col", default=None)
    parser.add_argument("--time-unit", default=None)
    parser.add_argument("--voltage-unit", default=None)
    parser.add_argument("--current-unit", default=None)
    parser.add_argument("--supply-v", type=float, default=None)
    parser.add_argument("--delimiter", default=None)
    parser.add_argument("--meta-out", default=None)
    args = parser.parse_args(argv)

    try:
        summary = convert(
            args.input_path,
            args.output_path,
            time_col=args.time_col,
            voltage_col=args.voltage_col,
            current_col=args.current_col,
            time_unit=args.time_unit,
            voltage_unit=args.voltage_unit,
            current_unit=args.current_unit,
            supply_v=args.supply_v,
            delimiter=args.delimiter,
            meta_path=args.meta_out,
        )
    except (OSError, IoTPowerError, canonical.IngestError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    time_info = summary["time"]
    print(
        f"wrote {summary['output']['path']}: {summary['rows']} rows, aggregation="
        f"{summary['aggregation']}, dt mean {time_info['dt_mean_s']:.6g} s"
    )
    for warning in summary["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())