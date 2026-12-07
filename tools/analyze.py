"""Analyse one power-capture run directory.

Inputs (run directory)::

    meta.json      # variant ZB0/ZB1/ESP0/ESP1/ESP1b, replicate, meter,
                   # supply_v, window_start_s, window_end_s, notes
    samples.csv    # canonical CSV: time_s,voltage_v,current_a
    reports.csv    # timestamp_iso or epoch_s (optional but required unless
                   # --allow-missing-reports)

Window selection: ``meta.window_start_s``/``window_end_s`` when both are
present, otherwise drop the first ``--warmup-s`` (180 s) and take
``--window-s`` (600 s).  A window shorter than 600 s is a hard error.

Outputs: ``metrics.json`` and ``summary.md`` in the run directory (or
``--out``); an optional matplotlib plot with ``--plot``.

Usage::

    python tools/analyze.py --run <run_dir> [--out <dir>] [--plot]

Exit codes: 0 = analysis written (see ``validity.valid``), 2 = input error,
3 = ``--require-valid`` and the run failed the validity checks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from array import array
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Sequence

_HERE = Path(__file__).resolve().parent
if str(_HERE.parent) not in sys.path:  # allow both `python tools/analyze.py` and `-m tools.analyze`
    sys.path.insert(0, str(_HERE.parent))

from tools import reports_check  # noqa: E402
from tools.power import canonical  # noqa: E402

SCHEMA = "power-metrics/1"
WARMUP_S = 180.0
WINDOW_S = 600.0
LOW_CURRENT_THRESHOLD_A = 1e-3
BASELINE_MEDIAN_MIN_A = 10e-3
SLEEP_MEDIAN_MAX_A = 5e-3
WAKE_P99_MIN_A = 20e-3
DEFAULT_CAPACITY_MAH = 2000.0
ENDURANCE_ASSUMPTIONS = (
    "理想 2000 mAh 电池（可用容量按标称值，未计老化/温度/截止电压）",
    "无 DC-DC/LDO 损耗（以窗口平均电流直接折算）",
    "放电全程电流恒定为窗口均值",
    "仅作量级粗估，不作为选型依据",
)

BASELINE_VARIANTS = ("ZB0", "ESP0")
LOW_POWER_VARIANTS = ("ZB1", "ESP1", "ESP1b")

# Sampling-event cadence: one 60 s sample event per minute, 600 s window =>
# 10-11 events.  Rows within 2 s belong to the same event (Zigbee sends four
# attribute reports per BME680 sample; ESPHome may log several entities too).
MIN_SAMPLE_EVENTS = 10
MAX_SAMPLE_EVENTS = 11
MAX_EVENT_INTERVAL_S = 65.0
REPORTS_CLUSTER_GAP_S = 2.0

METER_INFO = {
    "ppk2": {
        "name": "Nordic Power Profiler Kit II",
        "resolution": "uA level, 10 kHz stream via ppk2_api (adapter NOT verified on hardware)",
        "can_resolve_ua": True,
    },
    "ina228": {
        "name": "TI INA228",
        "resolution": "20-bit ADC; uA-level only with a suitable shunt/gain (not verified here)",
        "can_resolve_ua": True,
    },
    "iotpower_cc": {
        "name": "LuatOS IoT Power CC",
        "resolution": "1 Hz aggregated export: mA level, peaks under-reported, uA sleep unresolvable",
        "can_resolve_ua": False,
    },
}

METER_ALIASES = {
    "ppk2": "ppk2",
    "ppkii": "ppk2",
    "nordic_ppk2": "ppk2",
    "nordicppk2": "ppk2",
    "ina228": "ina228",
    "iotpower_cc": "iotpower_cc",
    "iot_power_cc": "iotpower_cc",
    "iotpower": "iotpower_cc",
    "iot_power": "iotpower_cc",
    "cc": "iotpower_cc",
    "luatos_cc": "iotpower_cc",
}


class AnalyzeError(RuntimeError):
    """Raised when a run directory cannot be analysed safely."""


class WindowError(AnalyzeError):
    """Raised when the measurement window cannot be established."""


class _CompensatedSum:
    """Neumaier-compensated summation (keeps 6e6-row integrals accurate)."""

    __slots__ = ("total", "compensation")

    def __init__(self) -> None:
        self.total = 0.0
        self.compensation = 0.0

    def add(self, value: float) -> None:
        total = self.total
        updated = total + value
        if abs(total) >= abs(value):
            self.compensation += (total - updated) + value
        else:
            self.compensation += (value - updated) + total
        self.total = updated

    def value(self) -> float:
        return self.total + self.compensation


def sha256_file(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_meta(run_dir: str | os.PathLike[str]) -> dict:
    path = os.path.join(run_dir, "meta.json")
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        meta = json.load(handle)
    if not isinstance(meta, dict):
        raise AnalyzeError(f"{path}: expected a JSON object, got {type(meta).__name__}")
    return meta


def resolve_window(
    meta: dict,
    duration_s: float,
    *,
    warmup_s: float = WARMUP_S,
    window_s: float = WINDOW_S,
) -> dict:
    """Return ``{start_s, end_s, source, ...}`` for the analysis window."""
    start = meta.get("window_start_s")
    end = meta.get("window_end_s")
    if (start is None) != (end is None):
        raise WindowError(
            "meta.json defines only one of window_start_s/window_end_s; set both or neither"
        )
    if start is not None and end is not None:
        try:
            start_value = float(start)
            end_value = float(end)
        except (TypeError, ValueError) as exc:
            raise WindowError(
                f"meta.json window bounds must be numbers, got {start!r}/{end!r}"
            ) from exc
        if not (math.isfinite(start_value) and math.isfinite(end_value)):
            raise WindowError(f"meta.json window bounds must be finite, got {start!r}/{end!r}")
        if end_value <= start_value:
            raise WindowError(
                f"meta.json window is empty: window_start_s={start_value} >= window_end_s={end_value}"
            )
        if end_value > duration_s + 1.0:
            raise WindowError(
                f"window end {end_value:.3f} s exceeds run duration {duration_s:.3f} s"
            )
        effective = end_value - start_value
        if effective + 0.5 < float(window_s):
            raise WindowError(
                f"effective window too short: declared {effective:.3f} s < required "
                f"{window_s:g} s (lower --window-s only for exploratory runs)"
            )
        return {
            "start_s": start_value,
            "end_s": end_value,
            "duration_s": effective,
            "source": "meta",
            "declared_duration_s": effective,
        }

    start_value = float(warmup_s)
    end_value = start_value + float(window_s)
    if duration_s + 1e-6 < end_value:
        available = max(0.0, duration_s - start_value)
        raise WindowError(
            f"effective window too short: only {available:.3f} s left after the "
            f"{warmup_s:g} s warm-up (run duration {duration_s:.3f} s, need {window_s:g} s)"
        )
    return {
        "start_s": start_value,
        "end_s": end_value,
        "duration_s": float(window_s),
        "source": "default_trim",
        "declared_duration_s": float(window_s),
    }


def integrate_trapezoid(times: Sequence[float], values: Sequence[float]) -> float:
    """Trapezoidal integral of ``values`` over possibly non-uniform ``times``."""
    if len(times) != len(values):
        raise ValueError(f"times and values differ in length ({len(times)} vs {len(values)})")
    if len(times) < 2:
        return 0.0
    total = _CompensatedSum()
    for index in range(1, len(times)):
        step = times[index] - times[index - 1]
        if step < 0.0:
            raise ValueError(f"times must be non-decreasing (index {index}: {step})")
        total.add(0.5 * (values[index] + values[index - 1]) * step)
    return total.value()


def percentiles(values: Sequence[float] | array, quantiles: Sequence[float]) -> dict[float, float]:
    """Percentiles of a numeric sequence (numpy when available, else histogram)."""
    count = len(values)
    if count == 0:
        return {quantile: float("nan") for quantile in quantiles}
    try:
        import numpy as np  # type: ignore

        if isinstance(values, array):
            data = np.frombuffer(values, dtype=np.float64)
        else:
            data = np.asarray(values, dtype=np.float64)
        return {quantile: float(np.percentile(data, quantile)) for quantile in quantiles}
    except ImportError:
        return _histogram_percentiles(values, quantiles)


def _histogram_percentiles(
    values: Sequence[float] | array, quantiles: Sequence[float], bins: int = 4096
) -> dict[float, float]:
    """Exact-enough percentiles without numpy (linear interpolation in bins)."""
    count = len(values)
    low = min(values)
    high = max(values)
    if high <= low:
        return {quantile: float(low) for quantile in quantiles}
    width = (high - low) / bins
    counts = [0] * bins
    for value in values:
        index = int((value - low) / width)
        if index >= bins:
            index = bins - 1
        counts[index] += 1
    targets = [quantile / 100.0 * (count - 1) for quantile in quantiles]
    result: dict[float, float] = {}
    cumulative = 0
    target_index = 0
    for bin_index, bin_count in enumerate(counts):
        if bin_count == 0:
            continue
        next_cumulative = cumulative + bin_count
        while target_index < len(targets) and targets[target_index] < next_cumulative:
            offset = targets[target_index] - cumulative
            fraction = (offset + 0.5) / bin_count
            fraction = min(max(fraction, 0.0), 1.0)
            result[quantiles[target_index]] = low + (bin_index + fraction) * width
            target_index += 1
        cumulative = next_cumulative
        if target_index >= len(targets):
            break
    for quantile in quantiles:
        result.setdefault(quantile, float(high))
    return result


def compute_window_metrics(
    rows: Iterable[tuple[float, float, float]],
    *,
    start_s: float,
    end_s: float,
    capacity_mah: float = DEFAULT_CAPACITY_MAH,
    low_current_a: float = LOW_CURRENT_THRESHOLD_A,
) -> dict:
    """Stream rows inside ``[start_s, end_s]`` into the metric set."""
    currents = array("d")
    charge = _CompensatedSum()
    energy = _CompensatedSum()
    voltage_integral = _CompensatedSum()
    low_current_time = _CompensatedSum()
    previous: tuple[float, float, float] | None = None
    count = 0
    first_t = None
    last_t = None
    current_min = math.inf
    current_max = -math.inf
    voltage_min = math.inf
    voltage_max = -math.inf

    for time_s, voltage_v, current_a in rows:
        if time_s < start_s:
            continue
        if time_s > end_s:
            break
        count += 1
        if first_t is None:
            first_t = time_s
        last_t = time_s
        currents.append(current_a)
        current_min = min(current_min, current_a)
        current_max = max(current_max, current_a)
        voltage_min = min(voltage_min, voltage_v)
        voltage_max = max(voltage_max, voltage_v)
        if previous is not None:
            step = time_s - previous[0]
            if step <= 0.0:
                raise AnalyzeError(
                    f"samples.csv is not strictly increasing at t={time_s} ({step} s step)"
                )
            mean_current = 0.5 * (current_a + previous[2])
            mean_voltage = 0.5 * (voltage_v + previous[1])
            charge.add(mean_current * step)
            energy.add(mean_voltage * mean_current * step)
            voltage_integral.add(mean_voltage * step)
            if mean_current < low_current_a:
                low_current_time.add(step)
        previous = (time_s, voltage_v, current_a)

    if count == 0:
        raise WindowError(f"no samples inside window {start_s:.3f}..{end_s:.3f} s")
    if count == 1:
        raise WindowError(
            f"only one sample inside window {start_s:.3f}..{end_s:.3f} s; cannot integrate"
        )

    span = last_t - first_t
    if span <= 0.0:
        raise WindowError(f"window span is zero ({start_s:.3f}..{end_s:.3f} s)")
    average_dt = span / (count - 1)
    charge_coulomb = charge.value()
    energy_joule = energy.value()
    mean_current = charge_coulomb / span
    quantile_values = percentiles(currents, (50.0, 95.0, 99.0))
    hours = float("inf")
    if mean_current > 0.0:
        hours = capacity_mah / 1000.0 / mean_current
    return {
        "samples_in_window": count,
        "first_t_s": first_t,
        "last_t_s": last_t,
        "span_s": span,
        "average_dt_s": average_dt,
        "current_a": {
            "mean": mean_current,
            "min": current_min,
            "max": current_max,
            "p50": quantile_values[50.0],
            "p95": quantile_values[95.0],
            "p99": quantile_values[99.0],
        },
        "voltage_v": {
            "mean": voltage_integral.value() / span,
            "min": voltage_min,
            "max": voltage_max,
        },
        "charge": {"coulomb": charge_coulomb, "mah": charge_coulomb / 3.6},
        "energy": {"joule": energy_joule, "mwh": energy_joule / 3.6},
        "below_low_current": {
            "threshold_a": low_current_a,
            "seconds": low_current_time.value(),
            "fraction": low_current_time.value() / span,
        },
        "endurance": {
            "capacity_mah": capacity_mah,
            "mean_current_a": mean_current,
            "hours": hours if math.isfinite(hours) else None,
            "days": (hours / 24.0) if math.isfinite(hours) else None,
            "assumptions": list(ENDURANCE_ASSUMPTIONS),
        },
    }


def resolve_meter(meter: str | None) -> tuple[str, dict | None, list[str]]:
    """Map a ``meta.meter`` value onto a known meter profile."""
    warnings: list[str] = []
    if not meter:
        warnings.append("meta.json has no meter; meter resolution checks skipped")
        return "", None, warnings
    key = str(meter).strip().lower().replace("-", "_").replace(" ", "_")
    canonical_key = METER_ALIASES.get(key)
    if canonical_key is None:
        warnings.append(f"unknown meter {meter!r}; meter resolution checks skipped")
        return key, None, warnings
    return canonical_key, METER_INFO[canonical_key], warnings


def check_validity(
    *,
    variant: str,
    median_a: float,
    p99_a: float,
    sample_events: int,
    event_intervals_ok: bool,
    window_ok: bool,
    meter_can_resolve_ua: bool | None,
    min_events: int = MIN_SAMPLE_EVENTS,
    max_events: int = MAX_SAMPLE_EVENTS,
) -> dict:
    """Apply the pre-registered validity rules for this experiment."""
    variant_key = str(variant or "").strip().upper()
    checks: dict[str, dict] = {}
    reasons: list[str] = []

    def record(name: str, ok: bool | None, detail: str) -> None:
        checks[name] = {"ok": ok, "detail": detail}

    record("window_coverage", window_ok, "600 s effective window covered by samples")
    if not window_ok:
        reasons.append("window_short")

    count_ok = min_events <= sample_events <= max_events
    record(
        "sampling_events",
        count_ok,
        f"{sample_events} sampling event(s) in window, expected {min_events}-{max_events}",
    )
    if sample_events < min_events:
        reasons.append("too_few_events")
    if sample_events > max_events:
        reasons.append("too_many_events")

    record(
        "event_intervals",
        event_intervals_ok,
        "adjacent sampling events at most 65 s apart",
    )
    if not event_intervals_ok:
        reasons.append("event_interval_too_long")

    if variant_key in BASELINE_VARIANTS:
        ok = median_a > BASELINE_MEDIAN_MIN_A
        record("baseline_current", ok, f"median {median_a * 1e3:.3f} mA > 10 mA")
        if not ok:
            reasons.append("median_below_baseline_threshold")
    elif variant_key in LOW_POWER_VARIANTS:
        sleep_ok = median_a < SLEEP_MEDIAN_MAX_A
        record("sleep_current", sleep_ok, f"median {median_a * 1e3:.3f} mA < 5 mA")
        if not sleep_ok:
            reasons.append("median_above_sleep_threshold")
        burst_ok = p99_a > WAKE_P99_MIN_A
        record("wake_burst", burst_ok, f"p99 {p99_a * 1e3:.3f} mA > 20 mA")
        if not burst_ok:
            reasons.append("no_wake_burst")
    else:
        record(
            "variant",
            False,
            f"unknown variant {variant!r}; expected one of {BASELINE_VARIANTS + LOW_POWER_VARIANTS}",
        )
        reasons.append("variant_unknown")

    if variant_key in LOW_POWER_VARIANTS and meter_can_resolve_ua is False:
        record("meter_resolution", False, "meter cannot resolve uA-level sleep current")
        reasons.append("meter_resolution_insufficient")
    elif meter_can_resolve_ua is None:
        record("meter_resolution", None, "meter unknown; resolution not checked")
    else:
        record("meter_resolution", True, "meter resolution sufficient for this variant")

    return {"valid": not reasons, "reasons": reasons, "checks": checks}


def _relative_report_times(times: Sequence[float], meta: dict, reports_path: str) -> tuple[list[float], str]:
    """Map report timestamps onto run-relative seconds."""
    if not times:
        return [], "empty"
    if min(times) >= 1e8:
        epoch_start = meta.get("epoch_start_s")
        if epoch_start is None:
            raise AnalyzeError(
                f"{reports_path}: timestamps are absolute epoch seconds but meta.json has no "
                "'epoch_start_s'; add it (epoch of the recording start) or export run-relative "
                "timestamps"
            )
        offset = float(epoch_start)
        return [value - offset for value in times], "epoch_minus_meta_start"
    return [float(value) for value in times], "run_relative"


def collect_reports(
    run_dir: str | os.PathLike[str],
    meta: dict,
    window: dict,
    *,
    cluster_gap_s: float = REPORTS_CLUSTER_GAP_S,
    min_events: int = MIN_SAMPLE_EVENTS,
    max_events: int = MAX_SAMPLE_EVENTS,
    max_interval_s: float = MAX_EVENT_INTERVAL_S,
    allow_missing: bool = False,
) -> dict:
    """Load reports.csv, cluster rows into sampling events and evaluate them."""
    path = os.path.join(run_dir, "reports.csv")
    if not os.path.exists(path):
        if not allow_missing:
            raise AnalyzeError(
                f"{path} not found; reports.csv is required to validate the sampling cadence "
                "(pass --allow-missing-reports to analyse anyway)"
            )
        return {
            "path": os.path.basename(path),
            "missing": True,
            "rows_total": 0,
            "rows_in_window": 0,
            "events_in_window": 0,
            "stats": None,
            "valid": False,
            "intervals_ok": False,
            "reasons": ["reports_missing"],
        }
    times = reports_check.load_report_times(path)
    relative, source = _relative_report_times(times, meta, path)
    start = window["start_s"] - 1e-6
    end = window["end_s"] + 1e-6
    rows_in_window = [value for value in relative if start <= value <= end]
    events = reports_check.cluster_timestamps(rows_in_window, gap_s=cluster_gap_s)
    stats = reports_check.event_stats(
        events,
        min_events=min_events,
        max_events=max_events,
        max_interval_s=max_interval_s,
    )
    return {
        "path": os.path.basename(path),
        "missing": False,
        "time_source": source,
        "cluster_gap_s": cluster_gap_s,
        "rows_total": len(relative),
        "rows_in_window": len(rows_in_window),
        "events_in_window": len(events),
        "first_event_s": events[0] if events else None,
        "last_event_s": events[-1] if events else None,
        "stats": stats,
        "valid": bool(stats["valid"]),
        "intervals_ok": bool(stats["monotonic"]) and not stats["too_long"],
        "reasons": list(stats["reasons"]),
    }


def _fmt(value: float | None, unit: str = "", digits: int = 3) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float) and not math.isfinite(value):
        return "n/a"
    return f"{value:.{digits}f} {unit}".strip()


def _fmt_milli(amps: float | None, digits: int = 3) -> str:
    if amps is None or not math.isfinite(amps):
        return "n/a"
    return f"{amps * 1e3:.{digits}f} mA"


def build_summary(run_name: str, metrics: dict) -> str:
    """Render the human-readable summary.md table."""
    meta = metrics["run"]
    window = metrics["window"]
    current = metrics["current"]
    voltage = metrics["voltage"]
    reports = metrics["reports"]
    validity = metrics["validity"]
    endurance = metrics["endurance"]

    lines = [
        f"# 功耗分析摘要 — {run_name}",
        "",
        "| 项目 | 值 |",
        "| --- | --- |",
        f"| 变体 | {meta.get('variant') or 'n/a'} |",
        f"| 重复 | {meta.get('replicate', 'n/a')} |",
        f"| 表计 | {metrics['meter']['label']} |",
        f"| 供电电压 | {_fmt(meta.get('supply_v'), 'V')} |",
        f"| 窗口 | {window['start_s']:.3f} – {window['end_s']:.3f} s"
        f"（{window['duration_s']:.3f} s，来源：{window['source']}） |",
        f"| 窗口样本数 | {metrics['samples']['in_window']} |",
        f"| 采样间隔（均值） | {metrics['samples']['average_dt_s'] * 1e3:.3f} ms |",
        f"| 平均电流 | {_fmt_milli(current['mean'])} |",
        f"| 最小/最大电流 | {_fmt_milli(current['min'])} / {_fmt_milli(current['max'])} |",
        f"| p50 / p95 / p99 电流 | {_fmt_milli(current['p50'])} /"
        f" {_fmt_milli(current['p95'])} / {_fmt_milli(current['p99'])} |",
        f"| 平均电压 | {_fmt(voltage['mean'], 'V')} |",
        f"| 电荷量 | {metrics['charge']['mah']:.6f} mAh（{metrics['charge']['coulomb']:.6f} C） |",
        f"| 能量 | {metrics['energy']['mwh']:.6f} mWh"
        f"（{metrics['energy']['joule']:.6f} J） |",
        f"| 峰值电流 | {_fmt_milli(current['max'])} |",
        f"| <1 mA 时间占比 | {metrics['below_low_current']['fraction'] * 100:.3f} %"
        f"（{metrics['below_low_current']['seconds']:.3f} s） |",
        f"| 报告行数（窗口内/总） | {reports['rows_in_window']} / {reports['rows_total']} |",
        f"| 采样事件数（窗口内） | {reports['events_in_window']}（期望 10–11，同一 "
        f"{reports.get('cluster_gap_s', REPORTS_CLUSTER_GAP_S):g} s 聚类算 1 次） |",
        f"| 事件间隔 min/mean/max | {_fmt(reports['interval']['min_s'], 's')} /"
        f" {_fmt(reports['interval']['mean_s'], 's')} / {_fmt(reports['interval']['max_s'], 's')} |",
        f"| 每采样事件能量 | {_fmt(metrics['energy']['mj_per_event'], 'mJ/event')} |",
        f"| 2000 mAh 续航粗估 | {_fmt(endurance['hours'], 'h', 2)}"
        f"（{_fmt(endurance['days'], 'd', 2)}） |",
        f"| 有效性 | {'PASS' if validity['valid'] else 'FAIL'} |",
        "",
        "## 有效性检查",
        "",
        "| 检查项 | 结果 | 说明 |",
        "| --- | --- | --- |",
    ]
    for name, check in validity["checks"].items():
        state = "PASS" if check["ok"] else ("FAIL" if check["ok"] is False else "SKIP")
        lines.append(f"| {name} | {state} | {check['detail']} |")
    if validity["reasons"]:
        lines += ["", "失败原因：", ""]
        lines += [f"- `{reason}`" for reason in validity["reasons"]]

    if metrics["warnings"]:
        lines += ["", "## 警告", ""]
        lines += [f"- {warning}" for warning in metrics["warnings"]]

    lines += [
        "",
        "## 假设与输入",
        "",
        "续航假设：",
        "",
    ]
    lines += [f"- {assumption}" for assumption in endurance["assumptions"]]
    lines += [
        "",
        "输入文件：",
        "",
    ]
    for label, info in metrics["inputs"].items():
        if info is None:
            lines.append(f"- {label}：缺失")
        else:
            lines.append(f"- {label}：`{info['path']}`（sha256 `{info['sha256'][:16]}…`）")
    if metrics["meter"]["note"]:
        lines += ["", f"表计说明：{metrics['meter']['note']}"]
    return "\n".join(lines) + "\n"


def _write_plot(
    samples_path: str,
    window: dict,
    output_path: str,
    *,
    max_points: int = 200_000,
) -> tuple[str | None, str | None]:
    """Render current (mA) vs time for the window; skip when matplotlib is absent."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None, "matplotlib is not installed; skipping plot (pip install matplotlib)"

    times: list[float] = []
    currents: list[float] = []
    rows = canonical.iter_canonical(samples_path)
    for time_s, _voltage, current in rows:
        if time_s < window["start_s"]:
            continue
        if time_s > window["end_s"]:
            break
        times.append(time_s)
        currents.append(current * 1e3)
    if not times:
        return None, "no samples in window; skipping plot"

    stride = max(1, len(times) // max_points)
    plt.figure(figsize=(11, 4.5))
    plt.plot(times[::stride], currents[::stride], linewidth=0.6)
    plt.xlabel("time (s)")
    plt.ylabel("current (mA)")
    plt.title(f"current over analysis window {window['start_s']:.0f}-{window['end_s']:.0f} s")
    plt.grid(alpha=0.3)
    plt.tight_layout()
    plt.savefig(output_path, dpi=120)
    plt.close()
    return output_path, None


def analyze_run(
    run_dir: str | os.PathLike[str],
    *,
    out_dir: str | os.PathLike[str] | None = None,
    make_plot: bool = False,
    capacity_mah: float = DEFAULT_CAPACITY_MAH,
    warmup_s: float = WARMUP_S,
    window_s: float = WINDOW_S,
    min_events: int = MIN_SAMPLE_EVENTS,
    max_events: int = MAX_SAMPLE_EVENTS,
    max_event_interval_s: float = MAX_EVENT_INTERVAL_S,
    reports_cluster_gap_s: float = REPORTS_CLUSTER_GAP_S,
    allow_missing_reports: bool = False,
) -> dict:
    """Analyse one run directory, write metrics.json + summary.md, return metrics."""
    run_path = os.path.abspath(str(run_dir))
    if not os.path.isdir(run_path):
        raise AnalyzeError(f"run directory not found: {run_path}")
    samples_path = os.path.join(run_path, "samples.csv")
    if not os.path.exists(samples_path):
        raise AnalyzeError(f"{samples_path} not found; run tools/power/canonical.py first")
    out_path = os.path.abspath(str(out_dir)) if out_dir else run_path
    os.makedirs(out_path, exist_ok=True)

    warnings: list[str] = []
    meta = load_meta(run_path)
    if not meta:
        warnings.append("meta.json missing or empty; variant/meter checks will fail")

    try:
        first_row = next(canonical.iter_canonical(samples_path, strict=False), None)
        if first_row is None:
            raise AnalyzeError(f"{samples_path}: contains no data rows (header only)")
        first_t = first_row[0]
        duration = canonical.last_timestamp(samples_path) - first_t
    except canonical.CanonicalFormatError as exc:
        raise AnalyzeError(str(exc)) from exc
    if duration <= 0.0:
        raise AnalyzeError(
            f"{samples_path}: run duration is {duration:.6f} s; need more than one distinct timestamp"
        )
    if abs(first_t) > 1e-9:
        warnings.append(
            f"samples.csv starts at t={first_t:.6f} s; window bounds are interpreted relative "
            "to that start"
        )

    window = resolve_window(meta, duration, warmup_s=warmup_s, window_s=window_s)
    if abs(window["duration_s"] - window_s) > 0.5:
        warnings.append(
            f"declared window is {window['duration_s']:.3f} s, not the pre-registered "
            f"{window_s:g} s"
        )

    def windowed_rows() -> Iterator[tuple[float, float, float]]:
        for time_s, voltage, current in canonical.iter_canonical(samples_path):
            yield time_s - first_t, voltage, current

    metrics = compute_window_metrics(
        windowed_rows(),
        start_s=window["start_s"],
        end_s=window["end_s"],
        capacity_mah=capacity_mah,
    )

    coverage_ok = (
        metrics["span_s"] + metrics["average_dt_s"] >= window["duration_s"] - 0.05
    )
    if not coverage_ok:
        raise WindowError(
            f"effective window too short: samples cover only {metrics['span_s']:.3f} s of the "
            f"declared {window['duration_s']:.3f} s window"
        )
    if window["end_s"] > duration + metrics["average_dt_s"]:
        warnings.append(
            f"window end {window['end_s']:.3f} s is beyond the last sample "
            f"({duration:.3f} s); the tail is covered by the trapezoid rule"
        )

    reports = collect_reports(
        run_path,
        meta,
        window,
        cluster_gap_s=reports_cluster_gap_s,
        min_events=min_events,
        max_events=max_events,
        max_interval_s=max_event_interval_s,
        allow_missing=allow_missing_reports,
    )
    reports_interval = (reports["stats"] or {}).get("intervals", {})
    reports_out = {
        "path": reports["path"],
        "missing": reports["missing"],
        "time_source": reports.get("time_source"),
        "cluster_gap_s": reports.get("cluster_gap_s", reports_cluster_gap_s),
        "rows_total": reports["rows_total"],
        "rows_in_window": reports["rows_in_window"],
        "events_in_window": reports["events_in_window"],
        "expected_events": [min_events, max_events],
        "max_event_interval_s": max_event_interval_s,
        "interval": {
            "min_s": reports_interval.get("min_s"),
            "mean_s": reports_interval.get("mean_s"),
            "max_s": reports_interval.get("max_s"),
        },
        "intervals_too_long": (reports["stats"] or {}).get("too_long", []),
        "valid": reports["valid"],
        "reasons": reports["reasons"],
    }
    mj_per_event = None
    if reports["events_in_window"]:
        mj_per_event = metrics["energy"]["joule"] * 1e3 / reports["events_in_window"]

    variant = str(meta.get("variant") or "")
    meter_key, meter_profile, meter_warnings = resolve_meter(meta.get("meter"))
    warnings.extend(meter_warnings)
    validity = check_validity(
        variant=variant,
        median_a=metrics["current_a"]["p50"],
        p99_a=metrics["current_a"]["p99"],
        sample_events=reports["events_in_window"],
        event_intervals_ok=bool(reports.get("intervals_ok")),
        window_ok=coverage_ok,
        meter_can_resolve_ua=None if meter_profile is None else meter_profile["can_resolve_ua"],
        min_events=min_events,
        max_events=max_events,
    )

    ingest_meta = canonical.load_ingest_meta(samples_path)
    if ingest_meta is None:
        warnings.append("samples.ingest.json missing; provenance for samples.csv is unknown")
    estimated_rate = None
    if ingest_meta and ingest_meta.get("time", {}).get("estimated_rate_hz"):
        estimated_rate = float(ingest_meta["time"]["estimated_rate_hz"])
    if estimated_rate is not None and estimated_rate < 500.0:
        warnings.append(
            f"samples.csv estimated rate {estimated_rate:.4g} Hz is too slow to resolve a "
            "2 s wake burst or uA-level sleep behaviour"
        )

    def file_info(path: str | None) -> dict | None:
        if path is None or not os.path.exists(path):
            return None
        return {"path": os.path.basename(path), "sha256": sha256_file(path)}

    result = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run": {
            "name": os.path.basename(run_path.rstrip(os.sep)),
            "path": os.path.basename(run_path.rstrip(os.sep)),
            "variant": meta.get("variant"),
            "replicate": meta.get("replicate"),
            "meter": meta.get("meter"),
            "supply_v": meta.get("supply_v"),
            "notes": meta.get("notes"),
        },
        "meter": {
            "key": meter_key,
            "label": (meter_profile["name"] if meter_profile else str(meta.get("meter") or "unknown")),
            "note": (meter_profile["resolution"] if meter_profile else "unknown meter"),
            "can_resolve_ua": None if meter_profile is None else meter_profile["can_resolve_ua"],
        },
        "window": window,
        "samples": {
            "in_window": metrics["samples_in_window"],
            "first_t_s": metrics["first_t_s"],
            "last_t_s": metrics["last_t_s"],
            "span_s": metrics["span_s"],
            "average_dt_s": metrics["average_dt_s"],
            "estimated_rate_hz": 1.0 / metrics["average_dt_s"] if metrics["average_dt_s"] else None,
            "run_duration_s": duration,
        },
        "current": metrics["current_a"],
        "voltage": metrics["voltage_v"],
        "charge": metrics["charge"],
        "energy": {
            "joule": metrics["energy"]["joule"],
            "mwh": metrics["energy"]["mwh"],
            "mj_per_event": mj_per_event,
        },
        "below_low_current": metrics["below_low_current"],
        "reports": reports_out,
        "endurance": metrics["endurance"],
        "validity": validity,
        "warnings": warnings,
        "inputs": {
            "meta.json": file_info(os.path.join(run_path, "meta.json")),
            "samples.csv": file_info(samples_path),
            "reports.csv": file_info(os.path.join(run_path, "reports.csv")),
            "samples.ingest.json": file_info(
                os.path.join(run_path, os.path.splitext(os.path.basename(samples_path))[0] + ".ingest.json")
            ),
        },
        "outputs": {
            "metrics_json": os.path.join(out_path, "metrics.json"),
            "summary_md": os.path.join(out_path, "summary.md"),
            "plot": None,
        },
    }

    metrics_path = os.path.join(out_path, "metrics.json")
    with open(metrics_path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    summary_path = os.path.join(out_path, "summary.md")
    with open(summary_path, "w", encoding="utf-8") as handle:
        handle.write(build_summary(result["run"]["name"], result))

    if make_plot:
        plot_path = os.path.join(out_path, "current_vs_time.png")
        written, note = _write_plot(samples_path, window, plot_path)
        result["outputs"]["plot"] = written
        if note:
            result["warnings"].append(note)
            print(f"warning: {note}", file=sys.stderr)
        with open(metrics_path, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
    return result


def _report_console(metrics: dict) -> None:
    current = metrics["current"]
    print(f"run: {metrics['run']['name']}")
    print(
        f"variant: {metrics['run']['variant']}  replicate: {metrics['run']['replicate']}"
        f"  meter: {metrics['run']['meter']}"
    )
    print(
        f"window: {metrics['window']['start_s']:.3f}..{metrics['window']['end_s']:.3f} s"
        f" ({metrics['window']['duration_s']:.3f} s, source={metrics['window']['source']})"
    )
    print(
        f"samples: {metrics['samples']['in_window']} in window, span {metrics['samples']['span_s']:.3f} s,"
        f" ~{metrics['samples']['estimated_rate_hz']:.4g} Hz"
    )
    print(
        "current mean/min/max: "
        f"{current['mean'] * 1e3:.4f} / {current['min'] * 1e3:.4f} / {current['max'] * 1e3:.4f} mA"
    )
    print(
        f"current p50/p95/p99: {current['p50'] * 1e3:.4f} / {current['p95'] * 1e3:.4f} /"
        f" {current['p99'] * 1e3:.4f} mA"
    )
    print(
        f"charge: {metrics['charge']['mah']:.6f} mAh   energy: {metrics['energy']['mwh']:.6f} mWh"
    )
    print(
        f"below 1 mA: {metrics['below_low_current']['fraction'] * 100:.2f} % of window time"
    )
    print(
        f"sampling events: {metrics['reports']['events_in_window']} in window"
        f" (expected {metrics['reports']['expected_events'][0]}-"
        f"{metrics['reports']['expected_events'][1]}), rows {metrics['reports']['rows_in_window']}"
        f"/{metrics['reports']['rows_total']}, valid={metrics['reports']['valid']}"
    )
    print(
        f"endurance (2000 mAh assumption): {metrics['endurance']['hours']:.2f} h"
        if metrics["endurance"]["hours"] is not None
        else "endurance: n/a"
    )
    state = "PASS" if metrics["validity"]["valid"] else "FAIL"
    print(f"validity: {state}" + (f" reasons={metrics['validity']['reasons']}" if metrics["validity"]["reasons"] else ""))
    for warning in metrics["warnings"]:
        print(f"warning: {warning}")
    print(f"wrote: {metrics['outputs']['metrics_json']}")
    print(f"wrote: {metrics['outputs']['summary_md']}")
    if metrics["outputs"]["plot"]:
        print(f"wrote: {metrics['outputs']['plot']}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python tools/analyze.py",
        description="Analyse one power-capture run (10 min window, metrics.json + summary.md).",
    )
    parser.add_argument("--run", required=True, help="run directory with samples.csv/meta.json")
    parser.add_argument("--out", default=None, help="output directory (default: the run directory)")
    parser.add_argument("--plot", action="store_true", help="render current_vs_time.png")
    parser.add_argument("--capacity-mah", type=float, default=DEFAULT_CAPACITY_MAH)
    parser.add_argument("--warmup-s", type=float, default=WARMUP_S)
    parser.add_argument("--window-s", type=float, default=WINDOW_S)
    parser.add_argument(
        "--min-events", type=int, default=MIN_SAMPLE_EVENTS, help="min sampling events in window"
    )
    parser.add_argument(
        "--max-events", type=int, default=MAX_SAMPLE_EVENTS, help="max sampling events in window"
    )
    parser.add_argument(
        "--max-event-interval",
        type=float,
        default=MAX_EVENT_INTERVAL_S,
        help="max seconds between adjacent sampling events",
    )
    parser.add_argument(
        "--cluster-gap",
        type=float,
        default=REPORTS_CLUSTER_GAP_S,
        help="rows closer than this (s) count as one sampling event",
    )
    parser.add_argument("--allow-missing-reports", action="store_true")
    parser.add_argument("--require-valid", action="store_true", help="exit 3 when validity fails")
    args = parser.parse_args(argv)

    try:
        metrics = analyze_run(
            args.run,
            out_dir=args.out,
            make_plot=args.plot,
            capacity_mah=args.capacity_mah,
            warmup_s=args.warmup_s,
            window_s=args.window_s,
            min_events=args.min_events,
            max_events=args.max_events,
            max_event_interval_s=args.max_event_interval,
            reports_cluster_gap_s=args.cluster_gap,
            allow_missing_reports=args.allow_missing_reports,
        )
    except (OSError, AnalyzeError, canonical.CanonicalFormatError, reports_check.ReportFormatError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    _report_console(metrics)
    if args.require_valid and not metrics["validity"]["valid"]:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())