"""Deterministic synthetic power waveform for unit tests and demos.

The waveform is analytically integrable, so tests can compare the
measured charge/energy against a closed-form value (tolerance < 0.1%):

* base load: 50 uA
* radio wake: 2 s @ 80 mA every 60 s (starts at t = 5 s)
* heater burst: 150 ms @ 12 mA every 60 s (starts at t = 30 s)
* supply: 3.0 V constant

Default run length is 780 s = 180 s warm-up + 600 s effective window,
matching the measurement protocol (10 min window after 180 s warm-up).
Two reports per minute boundary are emitted (one per 60 s) into
``reports.csv`` so the report-cadence checks have real data.

Usage::

    python tools/synthetic.py --out <run_dir>
    python tools/synthetic.py --out <run_dir> --rate 10000 --duration 780
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Sequence

DEFAULT_DURATION_S = 780.0
DEFAULT_RATE_HZ = 1000.0
DEFAULT_SUPPLY_V = 3.0
DEFAULT_VARIANT = "ZB1"
DEFAULT_BASE_EPOCH_S = 1796601600.0  # 2026-12-07T00:00:00Z
REPORT_OFFSET_S = 5.0
REPORT_PERIOD_S = 60.0


@dataclass
class WaveformSpec:
    """Analytic description of the synthetic waveform."""

    duration_s: float = DEFAULT_DURATION_S
    rate_hz: float = DEFAULT_RATE_HZ
    supply_v: float = DEFAULT_SUPPLY_V
    base_a: float = 50e-6
    radio_period_s: float = 60.0
    radio_offset_s: float = 5.0
    radio_duration_s: float = 2.0
    radio_a: float = 80e-3
    heater_period_s: float = 60.0
    heater_offset_s: float = 30.0
    heater_duration_s: float = 0.150
    heater_a: float = 12e-3

    def pulses(self) -> list[tuple[float, float, float]]:
        """Return ``(start_s, end_s, amplitude_a)`` for every burst."""
        result: list[tuple[float, float, float]] = []
        for period, offset, width, amplitude in (
            (self.radio_period_s, self.radio_offset_s, self.radio_duration_s, self.radio_a),
            (self.heater_period_s, self.heater_offset_s, self.heater_duration_s, self.heater_a),
        ):
            start = offset
            while start < self.duration_s:
                result.append((start, start + width, amplitude))
                start += period
        return sorted(result)

    def current_at(self, time_s: float) -> float:
        """Instantaneous current (A) at ``time_s``."""
        value = self.base_a
        for start, end, amplitude in self.pulses():
            if start <= time_s < end:
                value += amplitude
        return value


def _pulse_overlap(
    period: float, offset: float, width: float, t0: float, t1: float
) -> float:
    """Total time (s) a periodic pulse train overlaps ``[t0, t1)``."""
    if t1 <= t0 or width <= 0.0:
        return 0.0
    first = max(0, math.ceil((t0 - width - offset) / period))
    last = math.floor((t1 - offset) / period)
    total = 0.0
    for index in range(first, last + 1):
        start = offset + index * period
        end = start + width
        overlap = min(end, t1) - max(start, t0)
        if overlap > 0.0:
            total += overlap
    return total


def theory(spec: WaveformSpec, t0: float, t1: float) -> dict:
    """Closed-form charge/energy of ``spec`` over ``[t0, t1]``."""
    if t1 <= t0:
        raise ValueError(f"empty window: {t0} .. {t1}")
    base_charge = spec.base_a * (t1 - t0)
    radio_seconds = _pulse_overlap(
        spec.radio_period_s, spec.radio_offset_s, spec.radio_duration_s, t0, t1
    )
    heater_seconds = _pulse_overlap(
        spec.heater_period_s, spec.heater_offset_s, spec.heater_duration_s, t0, t1
    )
    radio_charge = spec.radio_a * radio_seconds
    heater_charge = spec.heater_a * heater_seconds
    charge = base_charge + radio_charge + heater_charge
    energy = spec.supply_v * charge
    return {
        "window_s": [t0, t1],
        "duration_s": t1 - t0,
        "charge": {"coulomb": charge, "mah": charge / 3.6},
        "energy": {"joule": energy, "mwh": energy / 3.6},
        "components": {
            "base": {"seconds": t1 - t0, "charge_coulomb": base_charge},
            "radio": {"seconds": radio_seconds, "charge_coulomb": radio_charge},
            "heater": {"seconds": heater_seconds, "charge_coulomb": heater_charge},
        },
        "mean_current_a": charge / (t1 - t0),
    }


def report_times(spec: WaveformSpec) -> list[float]:
    """Report timestamps (run-relative seconds) emitted by the synthetic node."""
    times: list[float] = []
    index = 0
    while True:
        timestamp = REPORT_OFFSET_S + index * REPORT_PERIOD_S
        if timestamp > spec.duration_s:
            break
        times.append(timestamp)
        index += 1
    return times


def _resolve_window(
    spec: WaveformSpec, window_start_s: float | None, window_end_s: float | None
) -> tuple[float, float, list[str]]:
    warnings: list[str] = []
    if (window_start_s is None) != (window_end_s is None):
        raise ValueError("pass both window_start_s and window_end_s, or neither")
    if window_start_s is not None and window_end_s is not None:
        start = float(window_start_s)
        end = float(window_end_s)
        if end <= start:
            raise ValueError(f"window is empty: {start} .. {end}")
        if end > spec.duration_s + 1e-9:
            raise ValueError(
                f"window end {end} s exceeds synthetic duration {spec.duration_s} s"
            )
        if abs((end - start) - 600.0) > 0.5:
            warnings.append(
                f"synthetic window is {end - start:g} s, not the 600 s protocol window"
            )
        return start, end, warnings

    start = 180.0
    end = start + 600.0
    if spec.duration_s + 1e-9 < end:
        start = 0.0
        end = spec.duration_s
        warnings.append(
            f"synthetic duration {spec.duration_s:g} s is shorter than the 780 s protocol; "
            f"using window 0..{spec.duration_s:g} s (tools/analyze.py will reject <600 s)"
        )
    return start, end, warnings


def make_run(
    out_dir: str,
    *,
    spec: WaveformSpec | None = None,
    variant: str = DEFAULT_VARIANT,
    replicate: int = 1,
    meter: str = "ppk2",
    window_start_s: float | None = None,
    window_end_s: float | None = None,
    base_epoch_s: float = DEFAULT_BASE_EPOCH_S,
    notes: str = "synthetic waveform (tools/synthetic.py), no measurement noise",
) -> dict:
    """Write samples.csv / meta.json / reports.csv into ``out_dir``."""
    spec = spec or WaveformSpec()
    if spec.rate_hz <= 0:
        raise ValueError("rate_hz must be > 0")
    if spec.duration_s <= 0:
        raise ValueError("duration_s must be > 0")

    start_s, end_s, warnings = _resolve_window(spec, window_start_s, window_end_s)
    os.makedirs(out_dir, exist_ok=True)

    pulses = spec.pulses()
    pulse_count = len(pulses)
    rows = int(round(spec.duration_s * spec.rate_hz)) + 1
    samples_path = os.path.join(out_dir, "samples.csv")
    report_path = os.path.join(out_dir, "reports.csv")

    base = spec.base_a
    supply = spec.supply_v
    rate = spec.rate_hz
    with open(samples_path, "w", encoding="utf-8", newline="") as handle:
        handle.write("time_s,voltage_v,current_a\n")
        buffer: list[str] = []
        pulse_index = 0
        for index in range(rows):
            time_s = index / rate
            while pulse_index < pulse_count and pulses[pulse_index][1] <= time_s:
                pulse_index += 1
            current = base
            if pulse_index < pulse_count:
                pulse_start, pulse_end, amplitude = pulses[pulse_index]
                if pulse_start <= time_s < pulse_end:
                    current += amplitude
            buffer.append(f"{time_s:.6f},{supply:.6f},{current:.9f}")
            if len(buffer) >= 8192:
                handle.write("\n".join(buffer) + "\n")
                buffer.clear()
        if buffer:
            handle.write("\n".join(buffer) + "\n")

    times = report_times(spec)
    with open(report_path, "w", encoding="utf-8", newline="") as handle:
        handle.write("timestamp_iso,epoch_s\n")
        for timestamp in times:
            epoch = base_epoch_s + timestamp
            iso = datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")
            handle.write(f"{iso},{epoch:.3f}\n")

    analytic = theory(spec, start_s, end_s)
    ingest_meta = {
        "schema": "power-ingest/1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meter": meter,
        "meter_note": "synthetic waveform: analytic values, no measurement noise",
        "source": {
            "path": "synthetic",
            "generator": "tools/synthetic.py",
            "waveform": asdict(spec),
            "columns": ["time_s", "voltage_v", "current_a"],
        },
        "output": {
            "path": os.path.basename(samples_path),
            "columns": ["time_s", "voltage_v", "current_a"],
        },
        "rows": rows,
        "time": {
            "normalized": True,
            "start_s": 0.0,
            "end_s": (rows - 1) / rate,
            "dt_min_s": 1.0 / rate,
            "dt_max_s": 1.0 / rate,
            "dt_mean_s": 1.0 / rate,
            "estimated_rate_hz": rate,
        },
        "warnings": [],
    }
    ingest_path = f"{os.path.splitext(samples_path)[0]}.ingest.json"
    with open(ingest_path, "w", encoding="utf-8") as handle:
        json.dump(ingest_meta, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    meta = {
        "variant": variant,
        "replicate": replicate,
        "meter": meter,
        "supply_v": spec.supply_v,
        "window_start_s": start_s,
        "window_end_s": end_s,
        "epoch_start_s": base_epoch_s,
        "notes": notes,
        "synthetic": {
            "generator": "tools/synthetic.py",
            "waveform": asdict(spec),
            "theory": analytic,
            "sampling_events_in_window": sum(
                1 for value in times if start_s <= value <= end_s
            ),
            "warnings": warnings,
        },
    }
    meta_path = os.path.join(out_dir, "meta.json")
    with open(meta_path, "w", encoding="utf-8") as handle:
        json.dump(meta, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    return {
        "out_dir": out_dir,
        "samples_path": samples_path,
        "meta_path": meta_path,
        "reports_path": report_path,
        "rows": rows,
        "reports": len(times),
        "window": {"start_s": start_s, "end_s": end_s},
        "theory": analytic,
        "warnings": warnings,
        "spec": spec,
    }


def _fmt_si(value: float, unit: str, digits: int = 4) -> str:
    if value is None:
        return "n/a"
    for scale, prefix in ((1e-3, "m"), (1e-6, "u"), (1e-9, "n")):
        if abs(value) < 1.0 and abs(value) >= scale:
            return f"{value / scale:.{digits}f} {prefix}{unit}"
    return f"{value:.{digits}f} {unit}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python tools/synthetic.py",
        description="Generate an analytically integrable synthetic power run (demo + tests).",
    )
    parser.add_argument("--out", required=True, help="run directory to write")
    parser.add_argument("--duration", type=float, default=DEFAULT_DURATION_S, help="seconds")
    parser.add_argument("--rate", type=float, default=DEFAULT_RATE_HZ, help="samples per second")
    parser.add_argument("--supply", type=float, default=DEFAULT_SUPPLY_V, help="supply voltage (V)")
    parser.add_argument("--variant", default=DEFAULT_VARIANT, help="ZB0/ZB1/ESP0/ESP1/ESP1b")
    parser.add_argument("--replicate", type=int, default=1)
    parser.add_argument("--meter", default="ppk2", help="meter label stored in meta.json")
    parser.add_argument("--window-start", type=float, default=None)
    parser.add_argument("--window-end", type=float, default=None)
    parser.add_argument("--base-ua", type=float, default=50.0, help="base current (uA)")
    parser.add_argument("--radio-ma", type=float, default=80.0, help="wake burst current (mA)")
    parser.add_argument("--radio-ms", type=float, default=2000.0, help="wake burst length (ms)")
    parser.add_argument("--heater-ma", type=float, default=12.0, help="heater burst current (mA)")
    parser.add_argument("--heater-ms", type=float, default=150.0, help="heater burst length (ms)")
    args = parser.parse_args(argv)

    spec = WaveformSpec(
        duration_s=args.duration,
        rate_hz=args.rate,
        supply_v=args.supply,
        base_a=args.base_ua * 1e-6,
        radio_a=args.radio_ma * 1e-3,
        radio_duration_s=args.radio_ms * 1e-3,
        heater_a=args.heater_ma * 1e-3,
        heater_duration_s=args.heater_ms * 1e-3,
    )
    try:
        run = make_run(
            args.out,
            spec=spec,
            variant=args.variant,
            replicate=args.replicate,
            meter=args.meter,
            window_start_s=args.window_start,
            window_end_s=args.window_end,
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    theory_info = run["theory"]
    print(f"wrote {run['samples_path']} ({run['rows']} rows @ {spec.rate_hz:g} Hz)")
    print(f"wrote {run['meta_path']}")
    print(f"wrote {run['reports_path']} ({run['reports']} reports)")
    print(
        f"window: {run['window']['start_s']:g}..{run['window']['end_s']:g} s"
        f" ({run['window']['end_s'] - run['window']['start_s']:g} s)"
    )
    print(
        f"theory charge: {theory_info['charge']['mah']:.6f} mAh"
        f" ({theory_info['charge']['coulomb']:.6f} C)"
    )
    print(
        f"theory energy: {theory_info['energy']['mwh']:.6f} mWh"
        f" ({theory_info['energy']['joule']:.6f} J)"
    )
    print(f"theory mean current: {_fmt_si(theory_info['mean_current_a'], 'A')}")
    print(
        "pulse seconds in window: radio "
        f"{theory_info['components']['radio']['seconds']:.3f} s, heater "
        f"{theory_info['components']['heater']['seconds']:.3f} s"
    )
    for warning in run["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())