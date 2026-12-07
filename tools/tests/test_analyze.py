"""Unit tests for the power metering / analysis toolchain (stdlib unittest only).

Run with::

    python -m unittest tools.tests.test_analyze -v

Fixtures are generated into temporary directories; no large files are kept
in the repository.
"""

from __future__ import annotations

import contextlib
import inspect
import io
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_PROJECT_ROOT = _HERE.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from tools import analyze, reports_check, synthetic  # noqa: E402
from tools.power import canonical, iotpower_cc, ppk2  # noqa: E402


class PowerToolTestCase(unittest.TestCase):
    """Shared fixture helpers."""

    def temp_dir(self) -> str:
        path = tempfile.mkdtemp(prefix="eai_power_")
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def synthetic_run(
        self,
        *,
        duration_s: float = 780.0,
        rate_hz: float = 100.0,
        window_start_s: float | None = None,
        window_end_s: float | None = None,
        variant: str = "ZB1",
        meter: str = "ppk2",
        name: str = "run",
    ) -> tuple[str, dict]:
        run_dir = os.path.join(self.temp_dir(), name)
        run = synthetic.make_run(
            run_dir,
            spec=synthetic.WaveformSpec(duration_s=duration_s, rate_hz=rate_hz),
            variant=variant,
            meter=meter,
            window_start_s=window_start_s,
            window_end_s=window_end_s,
        )
        return run_dir, run

    def write_raw_csv(self, path: str, text: str) -> str:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        return path

    def read_canonical(self, path: str) -> list[tuple[float, float, float]]:
        return list(canonical.iter_canonical(path))


class SyntheticAnalyticTests(PowerToolTestCase):
    def test_energy_and_charge_match_analytic_within_0_1_percent(self) -> None:
        run_dir, run = self.synthetic_run(duration_s=780.0, rate_hz=100.0)
        metrics = analyze.analyze_run(run_dir)
        theory = run["theory"]

        charge_error = abs(metrics["charge"]["coulomb"] - theory["charge"]["coulomb"]) / theory[
            "charge"
        ]["coulomb"]
        energy_error = abs(metrics["energy"]["joule"] - theory["energy"]["joule"]) / theory[
            "energy"
        ]["joule"]
        self.assertLess(charge_error, 1e-3, f"charge relative error {charge_error:.3e}")
        self.assertLess(energy_error, 1e-3, f"energy relative error {energy_error:.3e}")
        # Same waveform, same window, so the two integrals agree by construction.
        self.assertAlmostEqual(
            metrics["energy"]["joule"],
            metrics["voltage"]["mean"] * metrics["charge"]["coulomb"],
            places=9,
        )
        self.assertEqual(metrics["window"]["source"], "meta")
        self.assertEqual(metrics["reports"]["events_in_window"], 10)
        self.assertTrue(metrics["reports"]["valid"], metrics["reports"]["reasons"])
        self.assertTrue(metrics["validity"]["valid"], metrics["validity"]["reasons"])
        self.assertEqual(metrics["samples"]["in_window"], 600 * 100 + 1)
        self.assertTrue(os.path.exists(os.path.join(run_dir, "metrics.json")))
        self.assertTrue(os.path.exists(os.path.join(run_dir, "summary.md")))

    def test_meta_window_clips_samples_to_requested_range(self) -> None:
        run_dir, run = self.synthetic_run(
            duration_s=900.0,
            rate_hz=100.0,
            window_start_s=300.0,
            window_end_s=900.0,
        )
        metrics = analyze.analyze_run(run_dir)
        theory = synthetic.theory(synthetic.WaveformSpec(duration_s=900.0, rate_hz=100.0), 300.0, 900.0)
        self.assertEqual(metrics["window"]["start_s"], 300.0)
        self.assertEqual(metrics["window"]["end_s"], 900.0)
        self.assertEqual(metrics["window"]["source"], "meta")
        self.assertEqual(metrics["samples"]["in_window"], 600 * 100 + 1)
        self.assertAlmostEqual(metrics["samples"]["first_t_s"], 300.0, places=6)
        self.assertAlmostEqual(metrics["samples"]["last_t_s"], 900.0, places=6)
        error = abs(metrics["charge"]["coulomb"] - theory["charge"]["coulomb"]) / theory["charge"][
            "coulomb"
        ]
        self.assertLess(error, 1e-3, f"charge relative error {error:.3e}")
        # The first radio burst (5 s) must be excluded by the window.
        self.assertAlmostEqual(metrics["energy"]["joule"], theory["energy"]["joule"], delta=1e-3)

    def test_missing_meta_window_falls_back_to_180s_trim(self) -> None:
        run_dir, _ = self.synthetic_run(duration_s=780.0, rate_hz=100.0, name="no_window")
        meta_path = os.path.join(run_dir, "meta.json")
        with open(meta_path, "r", encoding="utf-8") as handle:
            meta = json.load(handle)
        meta.pop("window_start_s", None)
        meta.pop("window_end_s", None)
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump(meta, handle, indent=2)

        metrics = analyze.analyze_run(run_dir)
        self.assertEqual(metrics["window"]["source"], "default_trim")
        self.assertEqual(metrics["window"]["start_s"], 180.0)
        self.assertEqual(metrics["window"]["end_s"], 780.0)
        theory = synthetic.theory(synthetic.WaveformSpec(), 180.0, 780.0)
        error = abs(metrics["charge"]["coulomb"] - theory["charge"]["coulomb"]) / theory["charge"][
            "coulomb"
        ]
        self.assertLess(error, 1e-3)

    def test_short_run_is_rejected_with_clear_error(self) -> None:
        run_dir, _ = self.synthetic_run(duration_s=500.0, rate_hz=50.0, name="short")
        with self.assertRaises(analyze.WindowError) as context:
            analyze.analyze_run(run_dir)
        self.assertIn("600", str(context.exception))

    def test_declared_window_shorter_than_data_is_rejected_by_coverage(self) -> None:
        run_dir, _ = self.synthetic_run(
            duration_s=500.0,
            rate_hz=50.0,
            window_start_s=0.0,
            window_end_s=500.0,
            name="short_declared",
        )
        with self.assertRaises(analyze.WindowError) as context:
            analyze.analyze_run(run_dir)
        self.assertIn("effective window too short", str(context.exception))


def event_times(count: int = 11, start: float = 180.0, period: float = 60.0) -> list[float]:
    """Sampling-event timestamps spanning the 600 s window (180..780 s)."""
    return [start + period * index for index in range(count)]


class ReportCadenceTests(PowerToolTestCase):
    def test_four_rows_in_one_cluster_count_as_one_event(self) -> None:
        # Zigbee emits four attribute reports per BME680 sample; they must not
        # be counted as four samples.
        rows: list[float] = []
        for base in event_times(11):
            rows.extend([base, base + 0.2, base + 0.5, base + 0.9])
        events = reports_check.cluster_timestamps(rows, gap_s=2.0)
        self.assertEqual(len(rows), 44)
        self.assertEqual(len(events), 11)
        stats = reports_check.event_stats(events)
        self.assertTrue(stats["valid"], stats["reasons"])
        # Without clustering the same file would look like too many events.
        self.assertIn("too_many_events", reports_check.event_stats(rows)["reasons"])

    def test_missing_one_event_still_valid(self) -> None:
        events = event_times(11)
        stats = reports_check.event_stats(events[1:])  # 11 -> 10, a boundary event
        self.assertEqual(stats["count"], 10)
        self.assertTrue(stats["valid"], stats["reasons"])

    def test_missing_two_events_invalid(self) -> None:
        events = event_times(11)
        stats = reports_check.event_stats(events[2:])  # 11 -> 9
        self.assertEqual(stats["count"], 9)
        self.assertIn("too_few_events", stats["reasons"])
        self.assertFalse(stats["valid"])

    def test_middle_gap_invalid_even_with_ten_events(self) -> None:
        events = event_times(11)
        del events[5]  # 10 events, but one 120 s gap
        stats = reports_check.event_stats(events)
        self.assertEqual(stats["count"], 10)
        self.assertIn("interval_too_long", stats["reasons"])
        self.assertFalse(stats["valid"])

    def test_event_interval_upper_bound_is_65_seconds(self) -> None:
        self.assertTrue(reports_check.event_stats(event_times(11, period=60.0))["valid"])
        stats = reports_check.event_stats(event_times(10, period=65.0))
        self.assertTrue(stats["valid"], stats["reasons"])
        stats = reports_check.event_stats(event_times(10, period=66.0))
        self.assertIn("interval_too_long", stats["reasons"])

    def test_reports_check_cli_defaults_reject_nine_events(self) -> None:
        work = self.temp_dir()

        def write(events: list[float]) -> str:
            path = os.path.join(work, "reports.csv")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("epoch_s\n")
                for event in events:
                    handle.write(f"{event:.3f}\n")
            return path

        path = write(event_times(9))
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = reports_check.main(["--reports", path])
        self.assertEqual(exit_code, 1)
        self.assertIn("too_few_events", stdout.getvalue())
        self.assertIn("sampling events: 9", stdout.getvalue())

        path = write(event_times(10))
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exit_code = reports_check.main(["--reports", path])
        self.assertEqual(exit_code, 0)
        self.assertIn("valid: True", stdout.getvalue())

    def test_protocol_defaults_are_ten_to_eleven_events(self) -> None:
        self.assertEqual(reports_check.DEFAULT_MIN_EVENTS, 10)
        self.assertEqual(reports_check.DEFAULT_MAX_EVENTS, 11)
        self.assertEqual(analyze.MIN_SAMPLE_EVENTS, 10)
        self.assertEqual(analyze.MAX_SAMPLE_EVENTS, 11)
        self.assertEqual(
            inspect.signature(analyze.analyze_run).parameters["min_events"].default, 10
        )
        self.assertEqual(
            inspect.signature(analyze.collect_reports).parameters["min_events"].default, 10
        )

    def test_collect_reports_counts_events_not_rows(self) -> None:
        run_dir, _ = self.synthetic_run()
        meta = analyze.load_meta(run_dir)
        window = {"start_s": 180.0, "end_s": 780.0}
        path = os.path.join(run_dir, "reports.csv")
        base = float(meta["epoch_start_s"])

        def write_reports(events: list[float]) -> None:
            # every sampling event appears as 4 same-cluster attribute rows
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("timestamp_iso,epoch_s\n")
                for event in events:
                    for offset in (0.0, 0.2, 0.5, 0.9):
                        epoch = base + event + offset
                        handle.write(f"2026-12-07T00:00:00Z,{epoch:.3f}\n")

        eleven = [181.0 + 59.8 * index for index in range(11)]  # 11 events inside 180..780 s
        write_reports(eleven)
        reports = analyze.collect_reports(run_dir, meta, window)
        self.assertEqual(reports["rows_in_window"], 44)
        self.assertEqual(reports["events_in_window"], 11)
        self.assertTrue(reports["valid"], reports["reasons"])

        # Losing one event (11 -> 10) still passes.
        write_reports(eleven[1:])
        reports = analyze.collect_reports(run_dir, meta, window)
        self.assertEqual(reports["events_in_window"], 10)
        self.assertTrue(reports["valid"], reports["reasons"])

        # Losing two events (11 -> 9) fails.
        write_reports(eleven[2:])
        reports = analyze.collect_reports(run_dir, meta, window)
        self.assertEqual(reports["events_in_window"], 9)
        self.assertIn("too_few_events", reports["reasons"])
        self.assertFalse(reports["valid"])

    def test_iso_and_epoch_timestamps_agree(self) -> None:
        base = 1796601600.0
        events = [base + 5.0 + 60.0 * index for index in range(10)]
        self.assertTrue(reports_check.event_stats(events)["valid"])
        # parse_timestamp round-trips both representations.
        self.assertAlmostEqual(
            reports_check.parse_timestamp("2026-12-07T00:00:05Z"), base + 5.0, places=3
        )
        self.assertAlmostEqual(reports_check.parse_timestamp(str(base + 5.0)), base + 5.0, places=3)
        with self.assertRaises(reports_check.ReportFormatError):
            reports_check.parse_timestamp("2026-12-07T00:00:05")  # no timezone


class IngestUnitTests(PowerToolTestCase):
    def test_unit_conversion_ms_mv_ma(self) -> None:
        work = self.temp_dir()
        raw = os.path.join(work, "raw.csv")
        self.write_raw_csv(
            raw,
            "# meter export\n"
            "t;voltage;current\n"
            "0;3000;2.5\n"
            "500;3000;2.5\n"
            "1000;3000;2.5\n",
        )
        out = os.path.join(work, "samples.csv")
        summary = canonical.ingest(
            raw,
            out,
            time_col="t",
            voltage_col="voltage",
            current_col="current",
            time_unit="ms",
            voltage_unit="mV",
            current_unit="mA",
        )
        rows = self.read_canonical(out)
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(rows[0][0], 0.0)
        self.assertAlmostEqual(rows[1][0], 0.5)
        self.assertAlmostEqual(rows[2][0], 1.0)
        self.assertAlmostEqual(rows[1][1], 3.0)
        self.assertAlmostEqual(rows[1][2], 0.0025)
        self.assertEqual(summary["source"]["delimiter"], ";")
        self.assertTrue(os.path.exists(os.path.join(work, "samples.ingest.json")))

    def test_unit_conversion_us_and_ua_with_headerless_input(self) -> None:
        work = self.temp_dir()
        raw = os.path.join(work, "raw.csv")
        self.write_raw_csv(raw, "0,3000000,2500\n100,3000000,2500\n200,3000000,2500\n")
        out = os.path.join(work, "samples.csv")
        canonical.ingest(raw, out, time_unit="us", voltage_unit="uV", current_unit="uA")
        rows = self.read_canonical(out)
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(rows[1][0], 1e-4)
        self.assertAlmostEqual(rows[1][1], 3.0)
        self.assertAlmostEqual(rows[1][2], 0.0025)

    def test_current_unit_aliases(self) -> None:
        self.assertAlmostEqual(canonical.scale_for_unit("uA", "current"), 1e-6)
        self.assertAlmostEqual(canonical.scale_for_unit("µA", "current"), 1e-6)
        self.assertAlmostEqual(canonical.scale_for_unit("\u03bcA", "current"), 1e-6)
        self.assertAlmostEqual(canonical.scale_for_unit("mA", "current"), 1e-3)
        self.assertAlmostEqual(canonical.scale_for_unit("ms", "time"), 1e-3)
        self.assertAlmostEqual(canonical.scale_for_unit("mV", "voltage"), 1e-3)
        with self.assertRaises(canonical.IngestError):
            canonical.scale_for_unit("furlongs", "time")


class IngestErrorTests(PowerToolTestCase):
    def _raw(self, text: str) -> tuple[str, str]:
        work = self.temp_dir()
        raw = self.write_raw_csv(os.path.join(work, "raw.csv"), text)
        return raw, os.path.join(work, "samples.csv")

    def test_unknown_column_name_lists_available_columns(self) -> None:
        raw, out = self._raw("t,v,i\n0,3,0.001\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out, time_col="t", voltage_col="v", current_col="current")
        message = str(context.exception)
        self.assertIn("not found", message)
        self.assertIn("available columns", message)

    def test_nan_cell_is_an_error_not_zero(self) -> None:
        raw, out = self._raw("time_s,voltage_v,current_a\n0,3.0,0.001\n1,3.0,nan\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out)
        message = str(context.exception)
        self.assertIn("NaN/Inf", message)
        self.assertIn(":3", message)

    def test_blank_cell_is_an_error(self) -> None:
        raw, out = self._raw("time_s,voltage_v,current_a\n0,3.0,0.001\n1,,0.002\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out)
        self.assertIn("missing/blank", str(context.exception))

    def test_non_monotonic_time_is_rejected(self) -> None:
        raw, out = self._raw("time_s,voltage_v,current_a\n0,3.0,0.001\n1,3.0,0.001\n0.5,3.0,0.001\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out)
        self.assertIn("not strictly increasing", str(context.exception))

    def test_empty_file_and_short_rows(self) -> None:
        raw, out = self._raw("# only a comment\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out)
        self.assertIn("no data rows", str(context.exception))

        raw, out = self._raw("time_s,voltage_v,current_a\n0,3.0\n")
        with self.assertRaises(canonical.IngestError) as context:
            canonical.ingest(raw, out)
        self.assertIn("expected at least 3 columns", str(context.exception))

    def test_canonical_reader_rejects_missing_columns(self) -> None:
        work = self.temp_dir()
        path = self.write_raw_csv(
            os.path.join(work, "bad.csv"), "time_s,voltage_v\n0,3.0\n"
        )
        with self.assertRaises(canonical.CanonicalFormatError) as context:
            self.read_canonical(path)
        self.assertIn("missing canonical column", str(context.exception))


class IntegrationMathTests(PowerToolTestCase):
    def test_nonuniform_trapezoid_is_exact_for_linear_data(self) -> None:
        times = [0.0, 0.3, 1.0, 2.5, 3.0, 3.7]
        values = [time for time in times]  # linear: integral == area under the line
        expected = 0.5 * times[-1] ** 2
        self.assertAlmostEqual(analyze.integrate_trapezoid(times, values), expected, places=12)

    def test_nonuniform_trapezoid_handles_piecewise_constant_and_quadratic(self) -> None:
        times = [0.0, 1.0, 2.0, 4.0, 5.0]
        steps = [1.0, 1.0, 2.0, 1.0]
        exact = sum(steps)
        self.assertAlmostEqual(analyze.integrate_trapezoid(times, [1.0] * 5), exact, places=12)

        quadratic = [time**2 for time in times]
        approx = analyze.integrate_trapezoid(times, quadratic)
        exact_quadratic = times[-1] ** 3 / 3.0
        relative_error = abs(approx - exact_quadratic) / exact_quadratic
        # Known trapezoid discretisation error on a quadratic with coarse, non-uniform
        # steps; the point is that it stays bounded and is far better than a left rule.
        self.assertLess(relative_error, 0.05, f"trapezoid error {relative_error:.3e}")
        left_rule = sum(quadratic[index] * steps[index] for index in range(4))
        left_error = abs(left_rule - exact_quadratic) / exact_quadratic
        self.assertGreater(left_error, 5 * relative_error)

    def test_validity_rules(self) -> None:
        baseline_ok = analyze.check_validity(
            variant="ZB0",
            median_a=30e-3,
            p99_a=80e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=True,
        )
        self.assertTrue(baseline_ok["valid"], baseline_ok["reasons"])

        baseline_bad = analyze.check_validity(
            variant="ESP0",
            median_a=5e-3,
            p99_a=80e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=True,
        )
        self.assertIn("median_below_baseline_threshold", baseline_bad["reasons"])

        sleep_ok = analyze.check_validity(
            variant="ZB1",
            median_a=50e-6,
            p99_a=80e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=True,
        )
        self.assertTrue(sleep_ok["valid"], sleep_ok["reasons"])

        no_burst = analyze.check_validity(
            variant="ESP1",
            median_a=50e-6,
            p99_a=5e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=True,
        )
        self.assertIn("no_wake_burst", no_burst["reasons"])

        cc_meter = analyze.check_validity(
            variant="ZB1",
            median_a=50e-6,
            p99_a=80e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=False,
        )
        self.assertIn("meter_resolution_insufficient", cc_meter["reasons"])
        self.assertFalse(cc_meter["valid"])

        unknown_variant = analyze.check_validity(
            variant="XB9",
            median_a=50e-6,
            p99_a=80e-3,
            sample_events=10,
            event_intervals_ok=True,
            window_ok=True,
            meter_can_resolve_ua=True,
        )
        self.assertIn("variant_unknown", unknown_variant["reasons"])

    def test_summary_and_metrics_files_are_written(self) -> None:
        run_dir, _ = self.synthetic_run()
        analyze.analyze_run(run_dir)
        with open(os.path.join(run_dir, "metrics.json"), "r", encoding="utf-8") as handle:
            metrics = json.load(handle)
        self.assertEqual(metrics["schema"], analyze.SCHEMA)
        self.assertIn("validity", metrics)
        self.assertIn("energy", metrics)
        self.assertIsNotNone(metrics["inputs"]["samples.csv"]["sha256"])
        with open(os.path.join(run_dir, "summary.md"), "r", encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn("功耗分析摘要", summary)
        self.assertIn("有效性", summary)


class IoTPowerCCAdapterTests(PowerToolTestCase):
    def _write_cc_csv(self, path: str, rows: int = 60, current_ma: float = 2.5) -> str:
        lines = ["时间(s),电压(V),电流(mA)"]
        for index in range(rows):
            lines.append(f"{index},{3.0:.3f},{current_ma:.4f}")
        return self.write_raw_csv(path, "\n".join(lines) + "\n")

    def test_columns_are_mapped_and_1hz_is_flagged(self) -> None:
        work = self.temp_dir()
        raw = self._write_cc_csv(os.path.join(work, "cc.csv"))
        out = os.path.join(work, "samples.csv")
        summary = iotpower_cc.convert(raw, out)
        rows = self.read_canonical(out)
        self.assertEqual(len(rows), 60)
        self.assertAlmostEqual(rows[10][0], 10.0)
        self.assertAlmostEqual(rows[10][1], 3.0)
        self.assertAlmostEqual(rows[10][2], 0.0025)
        self.assertEqual(summary["aggregation"], "1hz")
        self.assertTrue(any("1 Hz" in warning for warning in summary["warnings"]))
        self.assertEqual(summary["meter"], "iotpower_cc")

    def test_units_inside_cells_override_header_units(self) -> None:
        work = self.temp_dir()
        raw = self.write_raw_csv(
            os.path.join(work, "cc_units.csv"),
            "时间(s),电压(V),电流\n"
            "0,3.0,2.5 mA\n"
            "1,3.0,2.5 mA\n",
        )
        out = os.path.join(work, "samples.csv")
        iotpower_cc.convert(raw, out)
        rows = self.read_canonical(out)
        self.assertAlmostEqual(rows[0][2], 0.0025)

    def test_missing_voltage_requires_supply_v(self) -> None:
        work = self.temp_dir()
        raw = self.write_raw_csv(
            os.path.join(work, "cc_nov.csv"), "时间(s),电流(mA)\n0,2.5\n1,2.5\n"
        )
        with self.assertRaises(iotpower_cc.IoTPowerError) as context:
            iotpower_cc.convert(raw, os.path.join(work, "samples.csv"))
        self.assertIn("--supply-v", str(context.exception))

        summary = iotpower_cc.convert(
            raw, os.path.join(work, "samples.csv"), supply_v=3.3
        )
        rows = self.read_canonical(os.path.join(work, "samples.csv"))
        self.assertAlmostEqual(rows[0][1], 3.3)
        self.assertTrue(any("nominal" in warning for warning in summary["warnings"]))

    def test_cc_run_is_invalid_for_low_power_variant(self) -> None:
        work = self.temp_dir()
        run_dir = os.path.join(work, "cc_run")
        os.makedirs(run_dir)
        raw = os.path.join(run_dir, "cc_export.csv")
        lines = ["时间(s),电压(V),电流(mA)"]
        for index in range(600):
            current = 80.0 if index == 100 else 2.5
            lines.append(f"{index},{3.0:.3f},{current:.4f}")
        self.write_raw_csv(raw, "\n".join(lines) + "\n")
        iotpower_cc.convert(raw, os.path.join(run_dir, "samples.csv"))

        epoch_start = 1796601600.0
        with open(os.path.join(run_dir, "meta.json"), "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "variant": "ZB1",
                    "replicate": 1,
                    "meter": "iotpower_cc",
                    "supply_v": 3.0,
                    "window_start_s": 0.0,
                    "window_end_s": 600.0,
                    "epoch_start_s": epoch_start,
                    "notes": "cc adapter integration test",
                },
                handle,
            )
        with open(os.path.join(run_dir, "reports.csv"), "w", encoding="utf-8") as handle:
            handle.write("timestamp_iso,epoch_s\n")
            from datetime import datetime, timezone

            for index in range(10):
                epoch = epoch_start + 5.0 + 60.0 * index
                iso = datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds")
                handle.write(f"{iso},{epoch:.3f}\n")

        metrics = analyze.analyze_run(run_dir)
        self.assertEqual(metrics["window"]["source"], "meta")
        self.assertIn("meter_resolution_insufficient", metrics["validity"]["reasons"])
        self.assertFalse(metrics["validity"]["valid"])
        self.assertEqual(metrics["reports"]["events_in_window"], 10)


class PPK2AdapterTests(PowerToolTestCase):
    def test_install_hint_mentions_package_and_unverified_status(self) -> None:
        self.assertIn("pip install ppk2-api", ppk2.INSTALL_HINT)
        self.assertIn("NOT verified", ppk2.INSTALL_HINT)

    def test_missing_backend_raises_actionable_error(self) -> None:
        if ppk2.available():
            self.skipTest("ppk2-api is installed; hardware-dependent path not exercised here")
        with self.assertRaises(ppk2.Ppk2Unavailable) as context:
            ppk2.load_backend()
        self.assertIn("pip install ppk2-api", str(context.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)