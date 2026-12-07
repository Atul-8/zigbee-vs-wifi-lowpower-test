"""Optional Nordic Power Profiler Kit II (PPK2) adapter.

Status: **NOT verified on hardware.**  The code path is written against the
documented ``ppk2_api`` surface and refuses to guess missing pieces; run one
known-load capture and compare against the official nRF Connect Power
Profiler before trusting any result.

Install the optional dependency (GPL-2.0, not vendored here)::

    pip install ppk2-api

Usage::

    python -m tools.power.ppk2 --out samples.csv --duration 780 \
        --rate 10000 --voltage-mv 3000 --port COM7 --mode source

The adapter writes the canonical ``time_s,voltage_v,current_a`` CSV plus a
``samples.ingest.json`` sidecar recording meter, mode, sample rate and the
capture coverage ratio.  Sample timestamps are derived from the sample index
and configured rate; the PPK2 stream can drop samples when the host polls
too slowly, so the coverage ratio (samples / (rate * wall time)) is recorded
and a warning is emitted below 0.98.  Use the API's multiprocessing variant
(``PPK2_MP``) when a long capture keeps overrunning.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Sequence

INSTALL_HINT = (
    "PPK2 support requires the optional package 'ppk2-api' (not installed):\n"
    "  pip install ppk2-api\n"
    "Usage/docs: https://github.com/IRNAS/ppk2-api-python (GPL-2.0)\n"
    "This adapter is NOT verified on real hardware; cross-check one known load "
    "against the official nRF Connect Power Profiler before trusting numbers."
)

METER_KEY = "ppk2"
DEFAULT_RATE_HZ = 10000.0


class Ppk2Unavailable(RuntimeError):
    """Raised when the ppk2_api backend or the device is unavailable."""


def load_backend():
    """Import ``ppk2_api`` lazily and return ``(module, PPK2_API)``."""
    try:
        module = importlib.import_module("ppk2_api")
    except ImportError as exc:
        raise Ppk2Unavailable(INSTALL_HINT) from exc
    api_class = getattr(module, "PPK2_API", None)
    if api_class is None:
        try:
            module = importlib.import_module("ppk2_api.ppk2_api")
        except ImportError as exc:
            raise Ppk2Unavailable(INSTALL_HINT) from exc
        api_class = getattr(module, "PPK2_API", None)
    if api_class is None:
        raise Ppk2Unavailable(
            INSTALL_HINT + "\n(imported ppk2_api but it exposes no PPK2_API class)"
        )
    return module, api_class


def available() -> bool:
    """True when the optional backend can be imported."""
    try:
        load_backend()
    except Ppk2Unavailable:
        return False
    return True


def list_devices() -> list[str]:
    """Enumerate connected PPK2 serial ports."""
    module, api_class = load_backend()
    enumerator = getattr(api_class, "list_devices", None)
    if enumerator is None:
        enumerator = getattr(module, "list_devices", None)
    if enumerator is None:
        raise Ppk2Unavailable(
            INSTALL_HINT + "\n(ppk2_api exposes no list_devices(); pass --port explicitly)"
        )
    return list(enumerator())


def capture(
    out_csv: str,
    *,
    duration_s: float = 780.0,
    sample_rate_hz: float = DEFAULT_RATE_HZ,
    source_voltage_mv: float = 3000.0,
    port: str | None = None,
    mode: str = "source",
    samples_unit: str = "uA",
    poll_interval_s: float = 0.02,
    meta_path: str | None = None,
    progress=None,
) -> dict:
    """Record one capture into the canonical CSV and return a summary dict."""
    if duration_s <= 0:
        raise ValueError("duration_s must be > 0")
    if sample_rate_hz <= 0:
        raise ValueError("sample_rate_hz must be > 0")
    mode_key = mode.strip().lower()
    if mode_key not in ("source", "ampere"):
        raise ValueError(f"mode must be 'source' or 'ampere', got {mode!r}")
    if samples_unit not in ("uA", "mA", "A"):
        raise ValueError(f"samples_unit must be uA/mA/A, got {samples_unit!r}")

    _, api_class = load_backend()
    resolved_port = port
    if resolved_port is None:
        devices = list_devices()
        if not devices:
            raise Ppk2Unavailable(
                "no PPK2 found; connect the device, install its USB driver and retry "
                "(or pass --port COMx)"
            )
        resolved_port = devices[0]

    amplitude_scale = {"uA": 1e-6, "mA": 1e-3, "A": 1.0}[samples_unit]
    voltage_nominal = float(source_voltage_mv) / 1000.0
    warnings: list[str] = []

    device = api_class(resolved_port)
    get_modifiers = getattr(device, "get_modifiers", None)
    if get_modifiers is not None:
        get_modifiers()

    if mode_key == "source":
        device.use_source_meter()
        device.set_source_voltage(int(source_voltage_mv))
        voltage_source = "configured source voltage (PPK2 regulates it)"
    else:
        device.use_ampere_meter()
        voltage_source = "nominal supply_v (ampere meter mode does not report V in this adapter)"

    set_rate = getattr(device, "set_sample_rate", None)
    if set_rate is None:
        warnings.append(
            "ppk2_api exposes no set_sample_rate(); using the device default rate, "
            "check the recorded sample timestamps against the rate you pass in"
        )
    else:
        set_rate(int(sample_rate_hz))

    get_samples = getattr(device, "get_samples", None)
    if get_samples is None:
        raise Ppk2Unavailable(
            INSTALL_HINT + "\n(ppk2_api.get_samples() missing; update ppk2-api)"
        )

    os.makedirs(os.path.dirname(os.path.abspath(out_csv)) or ".", exist_ok=True)
    sample_index = 0
    started_monotonic = time.monotonic()
    deadline = started_monotonic + float(duration_s)
    device.start_measuring()
    try:
        with open(out_csv, "w", encoding="utf-8", newline="") as sink:
            sink.write("time_s,voltage_v,current_a\n")
            buffer: list[str] = []
            while time.monotonic() < deadline:
                chunk = device.get_data()
                if isinstance(chunk, tuple):  # older ppk2_api returns (data, adc)
                    chunk = chunk[0]
                if not chunk:
                    time.sleep(poll_interval_s)
                    continue
                values = get_samples(chunk)
                for value in values:
                    time_s = sample_index / sample_rate_hz
                    sample_index += 1
                    buffer.append(f"{time_s:.6f},{voltage_nominal:.6f},{float(value) * amplitude_scale:.9f}")
                    if len(buffer) >= 8192:
                        sink.write("\n".join(buffer) + "\n")
                        buffer.clear()
            if buffer:
                sink.write("\n".join(buffer) + "\n")
    finally:
        device.stop_measuring()

    elapsed = time.monotonic() - started_monotonic
    expected_samples = sample_rate_hz * elapsed
    coverage = (sample_index / expected_samples) if expected_samples > 0 else 0.0
    if coverage < 0.98:
        warnings.append(
            f"capture coverage {coverage * 100:.1f}% (samples/expected): the PPK2 stream dropped "
            "samples, so timestamps are optimistic; poll faster or use PPK2_MP"
        )
    if sample_index == 0:
        raise Ppk2Unavailable(
            "PPK2 returned no samples; check wiring/port and that the DUT is drawing current"
        )

    summary = {
        "schema": "power-ingest/1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meter": METER_KEY,
        "meter_note": "PPK2 adapter NOT verified on hardware",
        "source": {
            "path": os.path.basename(out_csv),
            "port": resolved_port,
            "mode": mode_key,
            "sample_rate_hz": sample_rate_hz,
            "samples_unit": samples_unit,
            "voltage_mv": source_voltage_mv,
            "voltage_source": voltage_source,
        },
        "output": {
            "path": os.path.basename(out_csv),
            "columns": ["time_s", "voltage_v", "current_a"],
        },
        "rows": sample_index,
        "time": {
            "normalized": True,
            "start_s": 0.0,
            "end_s": sample_index / sample_rate_hz,
            "dt_mean_s": 1.0 / sample_rate_hz,
            "estimated_rate_hz": sample_rate_hz,
        },
        "capture": {
            "wall_time_s": elapsed,
            "coverage_ratio": coverage,
            "target_duration_s": duration_s,
        },
        "warnings": warnings,
    }
    target = meta_path
    if target is None:
        stem = os.path.splitext(os.path.abspath(out_csv))[0]
        target = f"{stem}.ingest.json"
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    if progress is not None:
        progress(summary)
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.power.ppk2",
        description="Capture a PPK2 run into the canonical CSV (requires ppk2-api, NOT verified).",
    )
    parser.add_argument("--out", default=None, help="canonical samples.csv to write")
    parser.add_argument("--duration", type=float, default=780.0, help="capture length (s)")
    parser.add_argument("--rate", type=float, default=DEFAULT_RATE_HZ, help="sample rate (Hz)")
    parser.add_argument("--voltage-mv", type=float, default=3000.0, help="source voltage (mV)")
    parser.add_argument("--port", default=None, help="serial port (default: first device)")
    parser.add_argument("--mode", default="source", choices=("source", "ampere"))
    parser.add_argument("--samples-unit", default="uA", choices=("uA", "mA", "A"))
    parser.add_argument("--poll-interval", type=float, default=0.02)
    parser.add_argument("--list-devices", action="store_true", help="list PPK2 ports and exit")
    args = parser.parse_args(argv)

    try:
        if args.list_devices:
            for device in list_devices():
                print(device)
            return 0
        if not args.out:
            parser.error("--out is required")
        summary = capture(
            args.out,
            duration_s=args.duration,
            sample_rate_hz=args.rate,
            source_voltage_mv=args.voltage_mv,
            port=args.port,
            mode=args.mode,
            samples_unit=args.samples_unit,
            poll_interval_s=args.poll_interval,
        )
    except (Ppk2Unavailable, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    capture_info = summary["capture"]
    print(
        f"wrote {summary['output']['path']}: {summary['rows']} samples over "
        f"{capture_info['wall_time_s']:.1f} s (coverage {capture_info['coverage_ratio'] * 100:.1f} %)"
    )
    for warning in summary["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    print(
        "note: PPK2 adapter is NOT verified on hardware; cross-check one known load "
        "against nRF Connect Power Profiler.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())