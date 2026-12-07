"""Contract tests for tools/gen_configs.py and tools/check_parity.py.

Every test builds a throwaway repository tree under a temporary directory, so
the tests never touch the real firmware submodules and need no network access.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]

OUTPUT_FILES = (
    Path("firmware-zigbee/main/experiment_config.h"),
    Path("firmware-esphome/packages/experiment.generated.yaml"),
    Path("generated/parity.json"),
)

ESP0_VARIANT = """\
# test fixture: baseline
packages:
  experiment: !include ../packages/experiment.generated.yaml
wifi:
  power_save_mode: none
"""

ESP1_VARIANT = """\
# test fixture: light sleep
packages:
  experiment: !include ../packages/experiment.generated.yaml
wifi:
  power_save_mode: light
power_management:
  - platform: esp32_power_management
    enable_light_sleep: true
    min_frequency: 40MHz
    max_frequency: 160MHz
"""

ESP1B_VARIANT = """\
# test fixture: deep-sleep pilot
packages:
  experiment: !include ../packages/experiment.generated.yaml
wifi:
  power_save_mode: none
deep_sleep:
  run_duration: 10s
  sleep_duration: 50s
"""

SDKCONFIG_BASE = """\
# shared defaults: both variants run the app cores at 160 MHz
CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160
"""

SDKCONFIG_ZB0 = """\
# ZB0 baseline: no power management
CONFIG_ESP_CONSOLE_NONE=y
CONFIG_ESP_CONSOLE_SECONDARY_NONE=y
CONFIG_LOG_DEFAULT_LEVEL_NONE=y
"""

SDKCONFIG_ZB1 = """\
# ZB1 sleepy end device
CONFIG_ESP_CONSOLE_NONE=y
CONFIG_ESP_CONSOLE_SECONDARY_NONE=y
CONFIG_LOG_DEFAULT_LEVEL_NONE=y
CONFIG_PM_ENABLE=y
CONFIG_FREERTOS_USE_TICKLESS_IDLE=y
CONFIG_IEEE802154_SLEEP_ENABLE=y
"""

ESP_BASE = """\
esp32:
  board: seeed_xiao_esp32c5
  cpu_frequency: 160MHz
"""


def _app_main_fixture(zb1_keep_alive: int = 5000) -> str:
    return (
        "#define ZB0_KEEP_ALIVE_MS (3000)\n"
        f"#define ZB1_KEEP_ALIVE_MS ({zb1_keep_alive})\n"
        "#define ZB_CPU_MAX_MHZ (160)\n"
        "#define ZB_CPU_MIN_MHZ_LOW_POWER (160)\n"
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ContractToolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="zigbee-vs-esphome-")
        self.root = Path(self._tmp.name)

        tools_dir = self.root / "tools"
        tools_dir.mkdir()
        for name in ("__init__.py", "gen_configs.py", "check_parity.py"):
            shutil.copy2(REPO_ROOT / "tools" / name, tools_dir / name)
        shutil.copy2(REPO_ROOT / "experiment.yaml", self.root / "experiment.yaml")

        (self.root / "firmware-zigbee").mkdir()
        self._write("firmware-zigbee/sdkconfig.defaults", SDKCONFIG_BASE)
        self._write("firmware-zigbee/sdkconfig.defaults.zb0", SDKCONFIG_ZB0)
        self._write("firmware-zigbee/sdkconfig.defaults.zb1", SDKCONFIG_ZB1)
        self._write(
            "firmware-zigbee/main/app_main.c",
            _app_main_fixture(),
        )

        self._write("firmware-esphome/common/base.yaml", ESP_BASE)

        self._write("firmware-esphome/variants/esp0-baseline.yaml", ESP0_VARIANT)
        self._write("firmware-esphome/variants/esp1-light-sleep.yaml", ESP1_VARIANT)
        self._write("firmware-esphome/variants/esp1b-deep-sleep.yaml", ESP1B_VARIANT)

        generated = self._run("gen_configs.py")
        self.assertEqual(
            generated.returncode,
            0,
            msg=f"generator failed:\n{generated.stdout}\n{generated.stderr}",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    # -- helpers ---------------------------------------------------------
    def _write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def _run(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(self.root / "tools" / script), *args],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )

    def _mutate_experiment(self, mutator) -> None:
        path = self.root / "experiment.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        mutator(data)
        path.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
            newline="\n",
        )

    def _assert_no_traceback(self, result: subprocess.CompletedProcess[str]) -> None:
        combined = result.stdout + result.stderr
        self.assertNotIn("Traceback (most recent call last)", combined)
        self.assertNotIn("ModuleNotFoundError", combined)

    # -- tests -----------------------------------------------------------
    def test_generation_is_idempotent_and_macros_match(self) -> None:
        first = {rel: (self.root / rel).read_bytes() for rel in OUTPUT_FILES}

        second_run = self._run("gen_configs.py")
        self.assertEqual(second_run.returncode, 0)
        self.assertIn("OK: all generated artifacts already up to date", second_run.stdout)

        second = {rel: (self.root / rel).read_bytes() for rel in OUTPUT_FILES}
        self.assertEqual(first, second)

        header = (self.root / OUTPUT_FILES[0]).read_text(encoding="utf-8")
        expected_macros = {
            "EXPERIMENT_SAMPLE_INTERVAL_MS": "60000",
            "EXPERIMENT_GAS_INTERVAL_MS": "60000",
            "EXPERIMENT_WARMUP_SAMPLES": "3",
            "EXPERIMENT_I2C_SDA": "9",
            "EXPERIMENT_I2C_SCL": "10",
            "EXPERIMENT_I2C_HZ": "100000",
            "EXPERIMENT_I2C_ADDR": "0x76",
            "EXPERIMENT_OS_TEMP": "8",
            "EXPERIMENT_OS_PRES": "4",
            "EXPERIMENT_OS_HUM": "4",
            "EXPERIMENT_IIR_FILTER": "3",
            "EXPERIMENT_HEATER_TEMP_C": "320",
            "EXPERIMENT_HEATER_DUR_MS": "150",
            "EXPERIMENT_REPORT_INTERVAL_MS": "60000",
            "EXPERIMENT_WINDOW_MS": "600000",
        }
        for macro, value in expected_macros.items():
            self.assertIn(f"#define {macro} ({value})", header)
        self.assertIn("AUTO-GENERATED, DO NOT EDIT", header)
        self.assertIn("#ifndef EXPERIMENT_CONFIG_H", header)

        package = yaml.safe_load(
            (self.root / OUTPUT_FILES[1]).read_text(encoding="utf-8")
        )
        sensors = package["sensor"]
        self.assertEqual(len(sensors), 1)
        bme = sensors[0]
        self.assertEqual(bme["platform"], "bme680")
        self.assertEqual(bme["address"], "${exp_i2c_address}")
        self.assertEqual(
            set(bme["temperature"]), {"name", "oversampling"}
        )
        self.assertEqual(bme["temperature"]["name"], "exp_temperature")
        self.assertEqual(bme["pressure"]["oversampling"], "${exp_os_pressure}")
        self.assertEqual(bme["heater"]["temperature"], "${exp_heater_temperature}")
        self.assertEqual(bme["heater"]["duration"], "${exp_heater_duration}")

    def test_check_mode_detects_sample_interval_drift(self) -> None:
        before = {rel: _sha256(self.root / rel) for rel in OUTPUT_FILES}

        def mutate(data: dict) -> None:
            data["sensor"]["sample_interval_s"] = 30
            data["measurement"]["settle_before_window_s"] = 90
            data["report"]["interval_s"] = 30

        self._mutate_experiment(mutate)
        result = self._run("gen_configs.py", "--check")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("DRIFT", result.stdout)

        after = {rel: _sha256(self.root / rel) for rel in OUTPUT_FILES}
        self.assertEqual(before, after, "check mode must not rewrite artifacts")

    def test_heater_tamper_makes_check_parity_fail(self) -> None:
        def mutate(data: dict) -> None:
            data["sensor"]["heater"]["temperature_c"] = 300

        self._mutate_experiment(mutate)
        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("RESULT: FAIL", result.stdout)
        self._assert_no_traceback(result)

    def test_missing_zigbee_variant_reports_pending(self) -> None:
        (self.root / "firmware-zigbee/sdkconfig.defaults.zb0").unlink()

        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 2, msg=result.stdout + result.stderr)
        self.assertIn("PENDING", result.stdout)
        self._assert_no_traceback(result)

    def test_legacy_and_nested_heater_keys_are_parsed(self) -> None:
        sys.path.insert(0, str(REPO_ROOT))
        try:
            from tools import check_parity
        finally:
            sys.path.pop(0)

        modern = check_parity.normalize_heater_block(
            {
                "heater": {
                    "temperature": "${exp_heater_temperature}",
                    "duration": "${exp_heater_duration}",
                }
            },
            {
                "exp_heater_temperature": "320",
                "exp_heater_duration": "150ms",
            },
        )
        legacy = check_parity.normalize_heater_block(
            {"heater_temperature": 320, "heater_duration": "150ms"}, {}
        )
        self.assertEqual(modern, {"enabled": True, "temperature_c": 320, "duration_ms": 150})
        self.assertEqual(legacy, modern)

    def test_keep_alive_source_mismatch_fails(self) -> None:
        self._write(
            "firmware-zigbee/main/app_main.c",
            _app_main_fixture(zb1_keep_alive=6000),
        )
        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("zigbee keep_alive constants", result.stdout)
        self._assert_no_traceback(result)

    def test_report_on_change_tamper_fails_after_regen(self) -> None:
        def mutate(data: dict) -> None:
            data["report"]["on_change"] = True

        self._mutate_experiment(mutate)
        regenerated = self._run("gen_configs.py")
        self.assertEqual(
            regenerated.returncode,
            0,
            msg=f"generator should accept a boolean, not silently ignore it:\n"
            f"{regenerated.stdout}\n{regenerated.stderr}",
        )

        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("experiment.yaml design values", result.stdout)
        self.assertIn("on_change", result.stdout)
        self._assert_no_traceback(result)

    def test_secondary_console_is_required(self) -> None:
        self._write(
            "firmware-zigbee/sdkconfig.defaults.zb1",
            SDKCONFIG_ZB1.replace("CONFIG_ESP_CONSOLE_SECONDARY_NONE=y\n", ""),
        )
        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("ZB1 sdkconfig defaults", result.stdout)
        self.assertIn("CONSOLE_SECONDARY_NONE", result.stdout)
        self._assert_no_traceback(result)

    def test_zb1_ieee802154_sleep_is_required(self) -> None:
        self._write(
            "firmware-zigbee/sdkconfig.defaults.zb1",
            SDKCONFIG_ZB1.replace("CONFIG_IEEE802154_SLEEP_ENABLE=y\n", ""),
        )
        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 1, msg=result.stdout + result.stderr)
        self.assertIn("ZB1 sdkconfig defaults", result.stdout)
        self.assertIn("IEEE802154_SLEEP_ENABLE", result.stdout)
        self._assert_no_traceback(result)

    def test_clean_tree_passes_check_parity(self) -> None:
        result = self._run("check_parity.py")
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("RESULT: PASS", result.stdout)
        self._assert_no_traceback(result)


if __name__ == "__main__":
    unittest.main(verbosity=2)