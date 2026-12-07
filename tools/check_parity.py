#!/usr/bin/env python3
"""Static parity checks for the Zigbee vs ESPHome experiment contract.

The single source of truth is ``experiment.yaml``.  This checker:

1. runs ``tools/gen_configs.py --check`` (generated artifacts must be current);
2. parses the generated Zigbee header and ESPHome package and compares every
   BME680 parameter against the YAML contract;
3. validates the Zigbee variant sdkconfig files (ZB0 baseline / ZB1 sleepy);
4. validates the ESPHome variant files (ESP0 baseline / ESP1 light sleep;
   ESP1b deep-sleep pilot), including the 2026.11 ``power_management`` schema;
5. rejects logger / web_server / ota and any second BME680 or extra sensor.

Exit codes
----------
0  all checks PASS
1  at least one FAIL
2  no FAIL, but an artifact is PENDING because a parallel-owned file does not
   exist yet (currently only the Zigbee sdkconfig variants use PENDING)

Usage
-----
::

    python tools/check_parity.py
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

try:  # script mode: python tools/check_parity.py
    from gen_configs import (
        ContractError,
        ESPHOME_REL,
        EXPERIMENT_REL,
        HEADER_REL,
        expected_values,
        load_experiment,
    )
except ImportError:  # package mode: python -m tools.check_parity / unit tests
    from tools.gen_configs import (  # type: ignore[no-redef]
        ContractError,
        ESPHOME_REL,
        EXPERIMENT_REL,
        HEADER_REL,
        expected_values,
        load_experiment,
    )


@dataclass
class Check:
    name: str
    status: str  # PASS | FAIL | PENDING
    detail: str


class ConfigError(ValueError):
    """A parsed configuration file violates the experiment contract."""


# ---------------------------------------------------------------------------
# Generic parsing helpers
# ---------------------------------------------------------------------------

DEFINE_RE = re.compile(r"^\s*#define\s+(EXPERIMENT_[A-Z0-9_]+)\s+(.+?)\s*$")


def _clean_int_token(token: str, ctx: str) -> int:
    token = token.split("//", 1)[0].strip()
    if token.startswith("(") and token.endswith(")"):
        token = token[1:-1].strip()
    try:
        return int(token, 0)
    except ValueError as exc:
        raise ConfigError(f"{ctx}: cannot parse integer from {token!r}") from exc


def parse_header(path: Path) -> dict[str, int]:
    """Parse ``#define EXPERIMENT_* ...`` macros from the generated header."""
    if not path.is_file():
        raise ConfigError(f"missing generated header: {path}")
    macros: dict[str, int] = {}
    for line_no, line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
    ):
        match = DEFINE_RE.match(line)
        if not match:
            continue
        name, value = match.group(1), match.group(2)
        macros[name] = _clean_int_token(value, f"{path.name}:{line_no} {name}")
    return macros


def parse_sdkconfig(path: Path) -> dict[str, str]:
    """Parse an ESP-IDF sdkconfig/defaults file, including ``is not set`` lines."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        unset = re.match(r"^#\s*(CONFIG_[A-Z0-9_]+)\s+is not set$", line)
        if unset:
            values[unset.group(1)] = "n"
            continue
        if line.startswith("#"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
            key = key.strip()
            if key.startswith("CONFIG_"):
                values[key] = value.strip()
    return values


class _IgnoreTagsLoader(yaml.SafeLoader):
    """SafeLoader that tolerates ESPHome tags (!include, !secret, !lambda)."""


def _ignore_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.ScalarNode):
        return loader.construct_scalar(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    return None


_IgnoreTagsLoader.add_multi_constructor("!", _ignore_tag)


def load_yaml_file(path: Path) -> Any:
    try:
        return yaml.load(
            path.read_text(encoding="utf-8", errors="replace"),
            Loader=_IgnoreTagsLoader,
        )
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path.name}: {exc}") from exc


def iter_scalars(node: Any):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from iter_scalars(key)
            yield from iter_scalars(value)
    elif isinstance(node, list):
        for value in node:
            yield from iter_scalars(value)
    elif isinstance(node, str):
        yield node


def find_key_paths(node: Any, key: str, path: tuple[str, ...] = ()) -> list[Any]:
    """Return every value stored under *key* anywhere in the YAML tree."""
    found: list[Any] = []
    if isinstance(node, dict):
        for child_key, value in node.items():
            child_path = path + (str(child_key),)
            if str(child_key) == key:
                found.append(value)
            found.extend(find_key_paths(value, key, child_path))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(find_key_paths(value, key, path + (str(index),)))
    return found


def has_scalar(node: Any, target: str) -> bool:
    return any(value.strip() == target for value in iter_scalars(node))


def parse_int_value(value: Any, ctx: str) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{ctx}: expected integer, got boolean {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip().lower()
        try:
            return int(text, 16) if text.startswith("0x") else int(text)
        except ValueError:
            pass
    raise ConfigError(f"{ctx}: expected integer, got {value!r}")


def parse_bool(value: Any, ctx: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ConfigError(f"{ctx}: expected boolean, got {value!r}")


def parse_pin(value: Any, ctx: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().upper()
    match = re.search(r"(\d+)$", text)
    if not match:
        raise ConfigError(f"{ctx}: cannot parse GPIO number from {value!r}")
    return int(match.group(1))


def parse_frequency_hz(value: Any, ctx: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().lower().replace(" ", "")
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(hz|khz|mhz)?", text)
    if not match:
        raise ConfigError(f"{ctx}: cannot parse frequency from {value!r}")
    number = float(match.group(1))
    unit = match.group(2) or "hz"
    multiplier = {"hz": 1, "khz": 1_000, "mhz": 1_000_000}[unit]
    return int(round(number * multiplier))


def parse_time_ms(value: Any, ctx: str) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    text = str(value).strip().lower().replace(" ", "")
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(ms|s|sec|secs|second|seconds|min|mins|m|h)", text)
    if not match:
        if re.fullmatch(r"[0-9]+", text):
            return int(text)
        raise ConfigError(f"{ctx}: cannot parse time period from {value!r}")
    number = float(match.group(1))
    unit = match.group(2)
    multiplier = {
        "ms": 1,
        "s": 1_000,
        "sec": 1_000,
        "secs": 1_000,
        "second": 1_000,
        "seconds": 1_000,
        "min": 60_000,
        "mins": 60_000,
        "m": 60_000,
        "h": 3_600_000,
    }[unit]
    return int(round(number * multiplier))


def parse_oversampling(value: Any, ctx: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().upper()
    if text == "NONE":
        return 0
    if text.endswith("X"):
        text = text[:-1]
    try:
        return int(text)
    except ValueError as exc:
        raise ConfigError(f"{ctx}: cannot parse oversampling from {value!r}") from exc


def parse_iir_filter(value: Any, ctx: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().upper()
    if text == "OFF":
        return 0
    if text.endswith("X"):
        text = text[:-1]
    try:
        return int(text)
    except ValueError as exc:
        raise ConfigError(f"{ctx}: cannot parse iir_filter from {value!r}") from exc


_SUBST_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def expand_substitutions(value: Any, substitutions: dict[str, Any], depth: int = 0) -> Any:
    """Resolve ESPHome ``${name}`` references (whole-value references keep type)."""
    if depth > 20:
        raise ConfigError("substitution recursion limit exceeded")
    if isinstance(value, str):
        whole = _SUBST_RE.fullmatch(value.strip())
        if whole:
            name = whole.group(1)
            if name not in substitutions:
                raise ConfigError(f"undefined substitution: {name}")
            return expand_substitutions(substitutions[name], substitutions, depth + 1)

        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in substitutions:
                raise ConfigError(f"undefined substitution: {name}")
            return str(expand_substitutions(substitutions[name], substitutions, depth + 1))

        return _SUBST_RE.sub(replace, value)
    if isinstance(value, list):
        return [expand_substitutions(item, substitutions, depth + 1) for item in value]
    if isinstance(value, dict):
        return {
            key: expand_substitutions(item, substitutions, depth + 1)
            for key, item in value.items()
        }
    return value


# ---------------------------------------------------------------------------
# Contract expectations
# ---------------------------------------------------------------------------

HEADER_MAP = {
    "sample_interval_ms": "EXPERIMENT_SAMPLE_INTERVAL_MS",
    "gas_interval_ms": "EXPERIMENT_GAS_INTERVAL_MS",
    "warmup_samples": "EXPERIMENT_WARMUP_SAMPLES",
    "i2c_sda": "EXPERIMENT_I2C_SDA",
    "i2c_scl": "EXPERIMENT_I2C_SCL",
    "i2c_hz": "EXPERIMENT_I2C_HZ",
    "i2c_addr": "EXPERIMENT_I2C_ADDR",
    "os_temp": "EXPERIMENT_OS_TEMP",
    "os_pres": "EXPERIMENT_OS_PRES",
    "os_hum": "EXPERIMENT_OS_HUM",
    "iir_filter": "EXPERIMENT_IIR_FILTER",
    "heater_temp_c": "EXPERIMENT_HEATER_TEMP_C",
    "heater_duration_ms": "EXPERIMENT_HEATER_DUR_MS",
    "report_interval_ms": "EXPERIMENT_REPORT_INTERVAL_MS",
    "window_ms": "EXPERIMENT_WINDOW_MS",
}

ESPHOME_COMMON_KEYS = (
    "i2c_sda",
    "i2c_scl",
    "i2c_hz",
    "i2c_addr",
    "sample_interval_ms",
    "report_interval_ms",
    "warmup_samples",
    "os_temp",
    "os_pres",
    "os_hum",
    "iir_filter",
    "heater_enabled",
    "heater_temp_c",
    "heater_duration_ms",
)

REQUIRED_SUBSTITUTIONS = (
    "exp_sample_interval",
    "exp_report_interval",
    "exp_warmup_samples",
    "exp_warmup_seconds",
    "exp_settle_before_window",
    "exp_window",
    "exp_replicates",
    "exp_i2c_sda",
    "exp_i2c_scl",
    "exp_i2c_frequency",
    "exp_i2c_address",
    "exp_os_temperature",
    "exp_os_pressure",
    "exp_os_humidity",
    "exp_iir_filter",
    "exp_heater_temperature",
    "exp_heater_duration",
    "exp_heater_enabled",
)

EXPECTED_ENTITY_NAMES = {
    "temperature": "exp_temperature",
    "pressure": "exp_pressure",
    "humidity": "exp_humidity",
    "gas_resistance": "exp_gas_resistance",
}


def normalize_heater_block(sensor: dict[str, Any], substitutions: dict[str, Any]) -> dict[str, Any]:
    """Support both 2026.11 ``heater:`` and legacy ``heater_temperature`` keys.

    Generated artifacts only ever use the 2026.11 nested block; the legacy keys
    are accepted here so older hand-written variant files can still be audited.
    """
    if not isinstance(sensor, dict):
        raise ConfigError("bme680 sensor entry must be a mapping")
    if "heater" in sensor:
        block = sensor["heater"]
        if block is None or block is False:
            return {"enabled": False, "temperature_c": 0, "duration_ms": 0}
        if not isinstance(block, dict):
            raise ConfigError("bme680.heater must be a mapping or null")
        temperature = block.get("temperature", 320)
        duration = block.get("duration", "150ms")
        return {
            "enabled": True,
            "temperature_c": parse_int_value(
                expand_substitutions(temperature, substitutions), "bme680.heater.temperature"
            ),
            "duration_ms": parse_time_ms(
                expand_substitutions(duration, substitutions), "bme680.heater.duration"
            ),
        }
    legacy_temperature = sensor.get("heater_temperature")
    legacy_duration = sensor.get("heater_duration")
    if legacy_temperature is None and legacy_duration is None:
        return {"enabled": False, "temperature_c": 0, "duration_ms": 0}
    return {
        "enabled": True,
        "temperature_c": parse_int_value(
            expand_substitutions(
                320 if legacy_temperature is None else legacy_temperature, substitutions
            ),
            "bme680.heater_temperature",
        ),
        "duration_ms": parse_time_ms(
            expand_substitutions(
                "150ms" if legacy_duration is None else legacy_duration, substitutions
            ),
            "bme680.heater_duration",
        ),
    }


def extract_esphome_package(
    root: Path,
) -> tuple[dict[str, Any] | None, list[str], list[str]]:
    """Return (resolved package values, problems, substitution problems)."""
    path = root / ESPHOME_REL
    if not path.is_file():
        return None, [f"missing generated package: {ESPHOME_REL.as_posix()}"], []
    document = load_yaml_file(path)
    if not isinstance(document, dict):
        return None, ["generated package must be a YAML mapping"], []

    substitutions = document.get("substitutions")
    substitutions = substitutions if isinstance(substitutions, dict) else {}
    problems: list[str] = []
    substitution_problems: list[str] = [
        key for key in REQUIRED_SUBSTITUTIONS if key not in substitutions
    ]

    i2c = document.get("i2c")
    sensors = document.get("sensor")
    if not isinstance(i2c, dict):
        problems.append("missing i2c block")
        i2c = {}
    if not isinstance(sensors, list) or len(sensors) != 1:
        problems.append(
            f"expected exactly one sensor entry, got "
            f"{len(sensors) if isinstance(sensors, list) else 'non-list'}"
        )
        return None, problems, substitution_problems
    sensor = sensors[0]
    if not isinstance(sensor, dict) or sensor.get("platform") != "bme680":
        problems.append("the only sensor entry must be platform: bme680")
        return None, problems, substitution_problems

    for entity, expected_name in EXPECTED_ENTITY_NAMES.items():
        block = sensor.get(entity)
        if not isinstance(block, dict):
            problems.append(f"missing bme680.{entity} block")
        elif block.get("name") != expected_name:
            problems.append(
                f"bme680.{entity}.name is {block.get('name')!r}, expected {expected_name!r}"
            )

    try:
        values: dict[str, Any] = {
            "i2c_sda": parse_pin(
                expand_substitutions(i2c.get("sda"), substitutions), "i2c.sda"
            ),
            "i2c_scl": parse_pin(
                expand_substitutions(i2c.get("scl"), substitutions), "i2c.scl"
            ),
            "i2c_hz": parse_frequency_hz(
                expand_substitutions(i2c.get("frequency", "100kHz"), substitutions),
                "i2c.frequency",
            ),
            "i2c_addr": parse_int_value(
                expand_substitutions(sensor.get("address", 0x76), substitutions),
                "bme680.address",
            ),
            "sample_interval_ms": parse_time_ms(
                expand_substitutions(sensor.get("update_interval", "60s"), substitutions),
                "bme680.update_interval",
            ),
            "report_interval_ms": parse_time_ms(
                expand_substitutions(
                    substitutions.get("exp_report_interval", "60s"), substitutions
                ),
                "substitutions.exp_report_interval",
            ),
            "warmup_samples": parse_int_value(
                expand_substitutions(
                    substitutions.get("exp_warmup_samples", 3), substitutions
                ),
                "substitutions.exp_warmup_samples",
            ),
            "os_temp": parse_oversampling(
                expand_substitutions(
                    (sensor.get("temperature") or {}).get("oversampling", "16X"),
                    substitutions,
                ),
                "bme680.temperature.oversampling",
            ),
            "os_pres": parse_oversampling(
                expand_substitutions(
                    (sensor.get("pressure") or {}).get("oversampling", "16X"),
                    substitutions,
                ),
                "bme680.pressure.oversampling",
            ),
            "os_hum": parse_oversampling(
                expand_substitutions(
                    (sensor.get("humidity") or {}).get("oversampling", "16X"),
                    substitutions,
                ),
                "bme680.humidity.oversampling",
            ),
            "iir_filter": parse_iir_filter(
                expand_substitutions(sensor.get("iir_filter", "OFF"), substitutions),
                "bme680.iir_filter",
            ),
        }
        heater = normalize_heater_block(sensor, substitutions)
        values.update(
            {
                "heater_enabled": heater["enabled"],
                "heater_temp_c": heater["temperature_c"],
                "heater_duration_ms": heater["duration_ms"],
            }
        )
    except ConfigError as exc:
        problems.append(str(exc))
        return None, problems, substitution_problems

    return values, problems, substitution_problems


# ---------------------------------------------------------------------------
# Variant / sdkconfig checks
# ---------------------------------------------------------------------------

EXCLUDED_DIR_PARTS = {
    ".git",
    ".venv",
    "venv",
    ".esphome",
    "node_modules",
    "packages",
    "build",
    ".pio",
    "__pycache__",
}


def discover_variants(root: Path) -> dict[str, list[Path]]:
    """Discover ESPHome variant files by filename stem (esp0*/esp1*/esp1b*)."""
    base = root / "firmware-esphome"
    found: dict[str, list[Path]] = {"esp0": [], "esp1": [], "esp1b": []}
    if not base.is_dir():
        return found
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in (".yaml", ".yml"):
            continue
        relative = path.relative_to(base)
        if any(part in EXCLUDED_DIR_PARTS for part in relative.parts[:-1]):
            continue
        stem = re.sub(r"[_\s]+", "-", path.stem.lower())
        if stem == "esp1b-deep-sleep":
            found["esp1b"].append(path)
        elif stem == "esp1-light-sleep":
            found["esp1"].append(path)
        elif stem == "esp0-baseline":
            found["esp0"].append(path)
        # Other esp1b-deep-sleep-10s50s.yaml / debug-usb-logs.yaml are intentionally
        # not "variants" (a void reproduction + a debug overlay).
    return found


def choose_variant(paths: list[Path], base: Path) -> tuple[Path | None, str | None]:
    if not paths:
        return None, None
    ranked = sorted(
        paths, key=lambda path: (0 if path.parent == base else 1, len(path.parts), str(path))
    )
    if len(ranked) > 1:
        names = ", ".join(path.relative_to(base).as_posix() for path in ranked)
        return ranked[0], f"ambiguous variant files: {names}"
    return ranked[0], None


def _power_save_values(document: Any) -> list[str]:
    return [str(value).strip().lower() for value in find_key_paths(document, "power_save_mode")]


def _truthy_values(values: list[Any]) -> bool:
    for value in values:
        if isinstance(value, bool) and value:
            return True
        if isinstance(value, str) and value.strip().lower() in ("true", "yes", "1", "on"):
            return True
    return False


def _platforms(document: Any) -> list[str]:
    platforms: list[str] = []
    for value in find_key_paths(document, "power_management"):
        items = value if isinstance(value, list) else [value]
        for item in items:
            if isinstance(item, dict) and item.get("platform") is not None:
                platforms.append(str(item["platform"]).strip())
    return platforms


def check_zigbee_keep_alive(root: Path) -> tuple[dict[str, int] | None, str | None]:
    """Scan firmware-zigbee/main sources for the per-variant ED keep_alive constants.

    Returns (values, pending_reason). ``pending_reason`` is set when app_main.c
    has not been written yet (parallel task); a present app_main.c without any
    parseable constant yields an empty dict, which the caller reports as FAIL.
    """
    main_dir = root / "firmware-zigbee" / "main"
    app_main = main_dir / "app_main.c"
    if not main_dir.is_dir():
        return None, "firmware-zigbee/main directory missing"
    if not app_main.is_file():
        return None, "firmware-zigbee/main/app_main.c not present yet"

    sources = sorted([*main_dir.glob("*.c"), *main_dir.glob("*.h")])
    if not sources:
        return None, "firmware-zigbee/main has no C sources"
    text = "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in sources
    )

    values: dict[str, int] = {}

    def assign(name: str, raw_value: str) -> None:
        upper = name.upper()
        value = int(raw_value)
        if "ZB0" in upper or "BASELINE" in upper:
            values["ZB0"] = value
        elif "ZB1" in upper or "LOW_POWER" in upper or "SLEEPY" in upper:
            values["ZB1"] = value

    macro_re = re.compile(
        r"#define\s+([A-Za-z0-9_]*KEEP_ALIVE[A-Za-z0-9_]*)\s+\(?(\d+)\)?", re.I
    )
    for match in macro_re.finditer(text):
        assign(match.group(1), match.group(2))

    assignment_re = re.compile(
        r"(?:const\s+)?(?:u?int(?:16|32)_t|unsigned(?:\s+int)?|int)\s+"
        r"([A-Za-z0-9_]*keep_alive[A-Za-z0-9_]*)\s*=\s*(\d+)\s*;",
        re.I,
    )
    for match in assignment_re.finditer(text):
        assign(match.group(1), match.group(2))

    ternary_re = re.compile(
        r"([A-Za-z0-9_]*KEEP_ALIVE[A-Za-z0-9_]*)\s*=\s*[^;?]*\?\s*(\d+)\s*:\s*(\d+)\s*;",
        re.I,
    )
    for match in ternary_re.finditer(text):
        values.setdefault("ZB1", int(match.group(2)))
        values.setdefault("ZB0", int(match.group(3)))

    # Fallback for a pair of unlabelled constants (e.g. KEEP_ALIVE_MS_3000 /
    # KEEP_ALIVE_MS_5000): the baseline value is the smaller poll period.
    if "ZB0" not in values and "ZB1" not in values:
        candidates = [
            int(match.group(2)) for match in macro_re.finditer(text)
        ] + [int(match.group(2)) for match in assignment_re.finditer(text)]
        distinct = sorted(set(candidates))
        if len(distinct) == 2:
            values["ZB0"], values["ZB1"] = distinct[0], distinct[1]

    return values, None


def check_yaml_variant_policy(contract: dict[str, Any]) -> tuple[Check, str]:
    """Validate the ESPHome policy declarations use real 2026.11 component names."""
    problems: list[str] = []
    for name in ("ESP0", "ESP1", "ESP1b"):
        entry = contract["variants"].get(name, {})
        if "esp32_power_management" in entry:
            problems.append(
                f"{name} uses legacy key esp32_power_management (boolean); "
                "use power_management + platform"
            )
    esp0 = contract["variants"]["ESP0"]
    if esp0.get("power_management") is not False:
        problems.append("ESP0.power_management must be false")
    if esp0.get("platform") != "none":
        problems.append("ESP0.platform must be none")
    if esp0.get("power_save_mode") != "none":
        problems.append("ESP0.power_save_mode must be none")

    esp1 = contract["variants"]["ESP1"]
    if esp1.get("power_management") is not True:
        problems.append("ESP1.power_management must be true")
    if esp1.get("platform") != "esp32_power_management":
        problems.append(
            "ESP1.platform must be esp32_power_management"
        )
    if esp1.get("enable_light_sleep") is not True:
        problems.append("ESP1.enable_light_sleep must be true")
    if esp1.get("power_save_mode") != "light":
        problems.append("ESP1.power_save_mode must be light")

    esp1b = contract["variants"]["ESP1b"]
    if esp1b.get("power_management") is not False:
        problems.append("ESP1b.power_management must be false (deep sleep pilot)")
    if esp1b.get("deep_sleep") is not True:
        problems.append("ESP1b.deep_sleep must be true")

    # Baseline variants run at a fixed 160 MHz.
    baseline_cpu = {"ZB0", "ESP0", "ESP1b"}
    for name in baseline_cpu:
        entry = contract["variants"][name]
        if entry.get("cpu_min_mhz") != 160 or entry.get("cpu_max_mhz") != 160:
            problems.append(
                f"{name} baseline CPU must be fixed at 160 MHz, got "
                f"{entry.get('cpu_min_mhz')}-{entry.get('cpu_max_mhz')}"
            )
    # ZB1 (Zigbee sleepy ED) mirrors the official light_sleep_end_device example: the CPU
    # is pinned to the boot frequency (160 MHz) and only automatic light sleep saves
    # power, so there is no DFS range any more (official light_sleep_end_device).
    zb1_cpu = contract["variants"]["ZB1"]
    if zb1_cpu.get("cpu_min_mhz") != 160 or zb1_cpu.get("cpu_max_mhz") != 160:
        problems.append(
            "ZB1 CPU must be fixed at 160 MHz (no DFS, official light_sleep_end_device), "
            f"got {zb1_cpu.get('cpu_min_mhz')}-{zb1_cpu.get('cpu_max_mhz')}"
        )
    # ESP1 light sleep uses the default crystal clock (no min_frequency in the variant):
    # setting min_frequency: 40MHz on a C5 (48MHz crystal) breaks esp_pm_configure and kills
    # light sleep, so min == max == 160 MHz (the crystal-derived default).
    esp1_cpu = contract["variants"]["ESP1"]
    if esp1_cpu.get("cpu_min_mhz") != 160 or esp1_cpu.get("cpu_max_mhz") != 160:
        problems.append(
            "ESP1 CPU must be fixed at 160 MHz (min_frequency removed, default crystal), got "
            f"{esp1_cpu.get('cpu_min_mhz')}-{esp1_cpu.get('cpu_max_mhz')}"
        )

    detail = (
        "ESP1: power_management=true, platform=esp32_power_management, "
        "enable_light_sleep=true; no legacy esp32_power_management boolean key"
    )
    return (
        Check(
            "experiment.yaml ESPHome policy",
            "FAIL" if problems else "PASS",
            "; ".join(problems) if problems else detail,
        ),
        detail,
    )


def check_design_values(contract: dict[str, Any]) -> Check:
    """Assert the fixed design values that generated artifacts alone cannot prove."""
    problems: list[str] = []
    sensor = contract["sensor"]
    report = contract["report"]
    measurement = contract["measurement"]
    esp1b = contract["variants"]["ESP1b"]

    if sensor.get("mode") != "forced":
        problems.append(
            f"sensor.mode={sensor.get('mode')!r}, expected 'forced'"
        )
    if report.get("on_change") is not False:
        problems.append(
            f"report.on_change={report.get('on_change')!r}, expected false"
        )
    expected_report_values = [
        "temperature",
        "humidity",
        "pressure",
        "gas_resistance",
    ]
    if list(report.get("values") or []) != expected_report_values:
        problems.append(
            f"report.values={report.get('values')!r}, expected "
            f"{expected_report_values}"
        )
    if measurement.get("window_s") != 600:
        problems.append(
            f"measurement.window_s={measurement.get('window_s')!r}, expected 600"
        )
    if measurement.get("settle_before_window_s") != 180:
        problems.append(
            "measurement.settle_before_window_s="
            f"{measurement.get('settle_before_window_s')!r}, expected 180"
        )
    if esp1b.get("run_duration_s") != 10:
        problems.append(
            f"variants.ESP1b.run_duration_s={esp1b.get('run_duration_s')!r}, "
            "expected 10"
        )
    if esp1b.get("sleep_duration_s") != 50:
        problems.append(
            f"variants.ESP1b.sleep_duration_s={esp1b.get('sleep_duration_s')!r}, "
            "expected 50"
        )

    return Check(
        "experiment.yaml design values",
        "FAIL" if problems else "PASS",
        "; ".join(problems)
        if problems
        else "mode=forced, on_change=false, 4 report values, "
        "window=600s, settle=180s, ESP1b run/sleep=10/50s",
    )


def check_zigbee_cpu(root: Path, contract: dict[str, Any]) -> Check:
    """Match ZB1 CPU min/max literals in app_main.c against experiment.yaml."""
    app_main = root / "firmware-zigbee" / "main" / "app_main.c"
    if not app_main.is_file():
        return Check(
            "zigbee CPU frequency contract",
            "PENDING",
            "firmware-zigbee/main/app_main.c not present yet",
        )
    text = app_main.read_text(encoding="utf-8", errors="replace")
    max_match = re.search(
        r"#define\s+ZB_CPU_MAX_MHZ\s+\(?(\d+)\)?", text
    )
    min_match = re.search(
        r"#define\s+ZB_CPU_MIN_MHZ_LOW_POWER\s+\(?(\d+)\)?", text
    )
    if not max_match or not min_match:
        return Check(
            "zigbee CPU frequency contract",
            "FAIL",
            "ZB_CPU_MAX_MHZ / ZB_CPU_MIN_MHZ_LOW_POWER not found in app_main.c",
        )
    source_max = int(max_match.group(1))
    source_min = int(min_match.group(1))
    zb0 = contract["variants"]["ZB0"]
    zb1 = contract["variants"]["ZB1"]
    problems: list[str] = []
    if source_max != zb1["cpu_max_mhz"]:
        problems.append(
            f"ZB_CPU_MAX_MHZ={source_max} != experiment.yaml ZB1.cpu_max_mhz="
            f"{zb1['cpu_max_mhz']}"
        )
    if source_min != zb1["cpu_min_mhz"]:
        problems.append(
            f"ZB_CPU_MIN_MHZ_LOW_POWER={source_min} != experiment.yaml "
            f"ZB1.cpu_min_mhz={zb1['cpu_min_mhz']}"
        )
    if source_max != zb0["cpu_max_mhz"]:
        problems.append(
            f"ZB_CPU_MAX_MHZ={source_max} != experiment.yaml ZB0.cpu_max_mhz="
            f"{zb0['cpu_max_mhz']}"
        )
    return Check(
        "zigbee CPU frequency contract",
        "FAIL" if problems else "PASS",
        "; ".join(problems)
        if problems
        else f"ZB0 fixed {zb0['cpu_max_mhz']}MHz; ZB1 {source_min}-{source_max}MHz",
    )


def check_esphome_cpu(
    root: Path, chosen: dict[str, Path | None], contract: dict[str, Any]
) -> Check:
    """Check ESPHome base cpu_frequency and ESP1 min/max against experiment.yaml."""
    base_path = root / "firmware-esphome" / "common" / "base.yaml"
    if not base_path.is_file():
        return Check(
            "esphome CPU frequency contract",
            "FAIL",
            "firmware-esphome/common/base.yaml missing (variants include it)",
        )
    try:
        base_doc = load_yaml_file(base_path)
        base_frequencies = find_key_paths(base_doc, "cpu_frequency")
        if not base_frequencies:
            return Check(
                "esphome CPU frequency contract",
                "FAIL",
                "esp32.cpu_frequency not found in common/base.yaml",
            )
        base_mhz = (
            parse_frequency_hz(base_frequencies[0], "common/base.yaml cpu_frequency")
            // 1_000_000
        )
    except ConfigError as exc:
        return Check("esphome CPU frequency contract", "FAIL", str(exc))

    esp0 = contract["variants"]["ESP0"]
    esp1 = contract["variants"]["ESP1"]
    esp1b = contract["variants"]["ESP1b"]
    problems: list[str] = []
    if base_mhz != esp0["cpu_max_mhz"]:
        problems.append(
            f"base cpu_frequency={base_mhz}MHz != ESP0.cpu_max_mhz="
            f"{esp0['cpu_max_mhz']}MHz"
        )
    if base_mhz != esp1b["cpu_max_mhz"]:
        problems.append(
            f"base cpu_frequency={base_mhz}MHz != ESP1b.cpu_max_mhz="
            f"{esp1b['cpu_max_mhz']}MHz"
        )
    if base_mhz != esp1["cpu_max_mhz"]:
        problems.append(
            f"base cpu_frequency={base_mhz}MHz != ESP1.cpu_max_mhz="
            f"{esp1['cpu_max_mhz']}MHz"
        )

    esp1_path = chosen.get("esp1")
    if esp1_path is None:
        return Check(
            "esphome CPU frequency contract",
            "PENDING",
            "ESP1 variant file not found (base cpu_frequency checked only)",
        )
    try:
        esp1_doc = load_yaml_file(esp1_path)
    except ConfigError as exc:
        return Check("esphome CPU frequency contract", "FAIL", str(exc))
    min_values = find_key_paths(esp1_doc, "min_frequency")
    max_values = find_key_paths(esp1_doc, "max_frequency")
    if not max_values:
        problems.append("ESP1 power_management.max_frequency missing")
    else:
        esp1_max = (
            parse_frequency_hz(max_values[0], "ESP1 max_frequency") // 1_000_000
        )
        if esp1_max != esp1["cpu_max_mhz"]:
            problems.append(
                f"ESP1 max_frequency={esp1_max}MHz != ESP1.cpu_max_mhz="
                f"{esp1['cpu_max_mhz']}MHz"
            )
        # min_frequency may be absent: the C5 crystal is 48 MHz, so slotting 40 MHz
        # breaks esp_pm_configure and kills light sleep; the crystal-derived default
        # (160 MHz) is used instead. If present, it must equal cpu_min_mhz.
        if min_values:
            esp1_min = (
                parse_frequency_hz(min_values[0], "ESP1 min_frequency") // 1_000_000
            )
            if esp1_min != esp1["cpu_min_mhz"]:
                problems.append(
                    f"ESP1 min_frequency={esp1_min}MHz != ESP1.cpu_min_mhz="
                    f"{esp1['cpu_min_mhz']}MHz"
                )
    return Check(
        "esphome CPU frequency contract",
        "FAIL" if problems else "PASS",
        "; ".join(problems)
        if problems
        else f"base {base_mhz}MHz; ESP1 {esp1['cpu_min_mhz']}-"
        f"{esp1['cpu_max_mhz']}MHz",
    )


def resolve_sdkconfig_cpu(effective: dict[str, str]) -> tuple[int | None, str]:
    """Resolve the ESP-IDF CPU frequency from a numeric or CHOICE sdkconfig symbol."""
    numeric = effective.get("CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ")
    if numeric is not None:
        try:
            return int(numeric), "CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=" + numeric
        except ValueError:
            return None, f"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ={numeric!r} is not an integer"

    choices = {
        int(match.group(1)): key
        for key, value in effective.items()
        if (match := re.fullmatch(r"CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_(\d+)", key))
        and value == "y"
    }
    if len(choices) == 1:
        mhz, key = next(iter(choices.items()))
        return mhz, f"{key}=y"
    if len(choices) > 1:
        return None, f"multiple CPU choice symbols set: {sorted(choices.values())}"
    return None, "CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ (numeric or _MHz choice) missing"


def check_zigbee_variant(
    root: Path, variant: str, require_pm: bool, cpu_expected_mhz: int
) -> Check:
    name = variant
    path = root / "firmware-zigbee" / f"sdkconfig.defaults.{variant.lower()}"
    if not path.is_file():
        return Check(
            f"{name} sdkconfig defaults",
            "PENDING",
            f"{path.relative_to(root).as_posix()} does not exist yet",
        )
    base = root / "firmware-zigbee" / "sdkconfig.defaults"
    effective = parse_sdkconfig(base)
    effective.update(parse_sdkconfig(path))

    problems: list[str] = []
    if require_pm:
        if effective.get("CONFIG_PM_ENABLE") != "y":
            problems.append("CONFIG_PM_ENABLE=y missing")
        if effective.get("CONFIG_FREERTOS_USE_TICKLESS_IDLE") != "y":
            problems.append("CONFIG_FREERTOS_USE_TICKLESS_IDLE=y missing")
    elif effective.get("CONFIG_PM_ENABLE") == "y":
        problems.append("CONFIG_PM_ENABLE=y must not be set for the baseline")

    for key in ("CONFIG_ESP_CONSOLE_NONE", "CONFIG_LOG_DEFAULT_LEVEL_NONE"):
        if effective.get(key) != "y":
            problems.append(f"{key}=y missing")

    # The primary-console switch alone is not enough: the secondary console
    # defaults to USB-Serial/JTAG on the C5 and keeps the USJ driver (and its
    # light-sleep lock) in the image.
    if effective.get("CONFIG_ESP_CONSOLE_SECONDARY_NONE") != "y":
        problems.append("CONFIG_ESP_CONSOLE_SECONDARY_NONE=y missing")
    if effective.get("CONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG") == "y":
        problems.append(
            "CONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG=y must not be set"
        )

    # ZB1 powers down the 802.15.4 modem during automatic light sleep; ZB0 has
    # no PM and must not enable the symbol.
    if require_pm:
        if effective.get("CONFIG_IEEE802154_SLEEP_ENABLE") != "y":
            problems.append("CONFIG_IEEE802154_SLEEP_ENABLE=y missing")
    elif effective.get("CONFIG_IEEE802154_SLEEP_ENABLE") == "y":
        problems.append(
            "CONFIG_IEEE802154_SLEEP_ENABLE=y must not be set for the baseline"
        )

    cpu_value, cpu_source = resolve_sdkconfig_cpu(effective)
    if cpu_value is None:
        problems.append(cpu_source)
    elif cpu_value != cpu_expected_mhz:
        problems.append(
            f"CPU={cpu_value}MHz via {cpu_source} != {cpu_expected_mhz}MHz"
        )

    if problems:
        return Check(f"{name} sdkconfig defaults", "FAIL", "; ".join(problems))
    return Check(
        f"{name} sdkconfig defaults",
        "PASS",
        f"CPU={cpu_expected_mhz}MHz ({cpu_source}), "
        + (
            "PM/tickless/console/log match the variant policy"
            if require_pm
            else "PM off, console/log off"
        ),
    )


def check_variant_policy(
    name: str, path: Path | None, kind: str
) -> tuple[Check, Check, Check, Any | None]:
    """Return (policy check, forbidden check, expansion check, parsed document)."""
    policy_name = f"{name} power policy"
    forbidden_name = f"{name} forbidden components"
    expansion_name = f"{name} contract guards"
    if path is None:
        pending = Check(policy_name, "PENDING", "variant file not found")
        pending2 = Check(forbidden_name, "PENDING", "variant file not found")
        pending3 = Check(expansion_name, "PENDING", "variant file not found")
        return pending, pending2, pending3, None

    try:
        document = load_yaml_file(path)
    except ConfigError as exc:
        failed = Check(policy_name, "FAIL", str(exc))
        return failed, failed, failed, None
    if not isinstance(document, dict):
        failed = Check(policy_name, "FAIL", "variant YAML must be a mapping")
        return failed, failed, failed, None

    policy_problems: list[str] = []
    save_modes = _power_save_values(document)
    if kind == "ESP0":
        if len(save_modes) != 1 or save_modes[0] != "none":
            policy_problems.append(
                f"wifi.power_save_mode must be exactly 'none', got {save_modes or 'missing'}"
            )
        if find_key_paths(document, "power_management") or find_key_paths(
            document, "esp32_power_management"
        ):
            policy_problems.append(
                "ESP0 must not enable power management "
                "(no power_management / esp32_power_management)"
            )
        elif has_scalar(document, "esp32_power_management"):
            policy_problems.append(
                "ESP0 must not reference the esp32_power_management platform"
            )
    else:  # ESP1
        if len(save_modes) != 1 or save_modes[0] != "light":
            policy_problems.append(
                f"wifi.power_save_mode must be exactly 'light', got {save_modes or 'missing'}"
            )
        modern = "esp32_power_management" in _platforms(document)
        legacy = bool(find_key_paths(document, "esp32_power_management"))
        has_light_sleep = _truthy_values(
            find_key_paths(document, "enable_light_sleep")
        )
        if modern:
            if not has_light_sleep:
                policy_problems.append("enable_light_sleep: true missing")
        elif legacy:
            policy_problems.append(
                "legacy top-level `esp32_power_management:` key is not the ESPHome "
                "2026.11 schema; use `power_management: - platform: "
                "esp32_power_management` with `enable_light_sleep: true`"
            )
        else:
            policy_problems.append(
                "missing power_management platform esp32_power_management"
            )
        if not has_light_sleep and not legacy:
            if "enable_light_sleep: true missing" not in policy_problems:
                policy_problems.append("enable_light_sleep: true missing")

    forbidden_problems: list[str] = []
    for key in ("web_server", "ota", "logger"):
        if find_key_paths(document, key):
            forbidden_problems.append(f"{key}: must not be configured")
    sensor_entries = document.get("sensor")
    if sensor_entries:
        forbidden_problems.append(
            "variant must not define sensor entries; the BME680 lives only in "
            "packages/experiment.generated.yaml"
        )
    if has_scalar(document, "bme680"):
        forbidden_problems.append(
            "variant references a bme680 platform; the generated package already "
            "defines the only one"
        )
    # `ota:` can legitimately be inherited from a package; only the variant file
    # itself is inspected here (comments are ignored by the YAML parser).

    guard_problems: list[str] = []
    if kind == "ESP1b":
        if not find_key_paths(document, "deep_sleep"):
            guard_problems.append("deep_sleep block missing (ESP1b is the pilot)")
        if _truthy_values(find_key_paths(document, "enable_light_sleep")):
            guard_problems.append(
                "ESP1b must not combine deep_sleep with enable_light_sleep"
            )

    policy = Check(
        policy_name,
        "FAIL" if policy_problems else "PASS",
        "; ".join(policy_problems)
        if policy_problems
        else ("power_save_mode=none, no PM" if kind == "ESP0" else "power_save_mode=light + PM light sleep"),
    )
    forbidden = Check(
        forbidden_name,
        "FAIL" if forbidden_problems else "PASS",
        "; ".join(forbidden_problems)
        if forbidden_problems
        else "no logger/web_server/ota, no extra sensor",
    )
    guards = Check(
        expansion_name,
        "FAIL" if guard_problems else "PASS",
        "; ".join(guard_problems)
        if guard_problems
        else ("deep_sleep pilot OK" if kind == "ESP1b" else "no extra contract requirements"),
    )
    return policy, forbidden, guards, document


# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------

def compare_maps(
    label: str,
    actual: dict[str, Any],
    expected: dict[str, Any],
    keys: tuple[str, ...] | list[str],
) -> list[str]:
    problems: list[str] = []
    for key in keys:
        if key not in actual:
            problems.append(f"{key}=missing")
        elif actual[key] != expected[key]:
            problems.append(f"{key}={actual[key]!r} != {expected[key]!r}")
    return problems


def format_detail(problems: list[str], pass_detail: str) -> str:
    return "; ".join(problems) if problems else pass_detail


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run_gen_check(root: Path) -> subprocess.CompletedProcess[str]:
    script = root / "tools" / "gen_configs.py"
    return subprocess.run(
        [sys.executable, str(script), "--check", "--root", str(root)],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )


def print_table(checks: list[Check]) -> None:
    width_name = max([len("Check")] + [len(check.name) for check in checks]) + 2
    width_status = 10
    width_detail = max([len("Detail")] + [len(check.detail) for check in checks]) + 2
    width_detail = min(width_detail, 110)
    border = (
        "+"
        + "-" * width_name
        + "+"
        + "-" * width_status
        + "+"
        + "-" * width_detail
        + "+"
    )

    def row(name: str, status: str, detail: str) -> str:
        detail = detail.replace("\n", " | ")
        if len(detail) > width_detail - 2:
            detail = detail[: width_detail - 5] + "..."
        return (
            "| "
            + name.ljust(width_name - 2)
            + " | "
            + status.ljust(width_status - 2)
            + " | "
            + detail.ljust(width_detail - 2)
            + " |"
        )

    print(border)
    print(row("Check", "Status", "Detail"))
    print(border)
    for check in checks:
        print(row(check.name, check.status, check.detail))
    print(border)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check Zigbee/ESPHome parity against experiment.yaml"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: parent of tools/)",
    )
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()
    checks: list[Check] = []

    # 1) Generated artifacts must be current.
    try:
        generated = run_gen_check(root)
        if generated.returncode == 0:
            checks.append(Check("generated artifacts", "PASS", generated.stdout.strip()))
        else:
            detail = (generated.stdout.strip() + " " + generated.stderr.strip()).strip()
            checks.append(
                Check(
                    "generated artifacts",
                    "FAIL",
                    detail or f"gen_configs.py --check exited {generated.returncode}",
                )
            )
    except OSError as exc:
        checks.append(Check("generated artifacts", "FAIL", f"cannot run generator: {exc}"))

    # 2) Load the contract.
    try:
        contract, _raw = load_experiment(root)
    except ContractError as exc:
        checks.append(Check("experiment.yaml contract", "FAIL", str(exc)))
        print_table(checks)
        print(f"RESULT: FAIL ({sum(1 for c in checks if c.status == 'FAIL')} failed)")
        return 1
    expected = expected_values(contract)
    checks.append(
        Check(
            "experiment.yaml contract",
            "PASS",
            f"schema_version={contract['schema_version']}, "
            f"board={contract['hardware']['board']}, "
            f"AP={contract['environment']['ap_channel']}/"
            f"{contract['environment']['ap_bw_mhz']}MHz, "
            f"ZB keep_alive="
            f"{contract['variants']['ZB0']['keep_alive_ms']}/"
            f"{contract['variants']['ZB1']['keep_alive_ms']}ms",
        )
    )

    yaml_policy_check, _yaml_policy_detail = check_yaml_variant_policy(contract)
    checks.append(yaml_policy_check)

    checks.append(
        Check(
            "environment AP/DTIM",
            "PASS",
            f"ap_channel={contract['environment']['ap_channel']}, "
            f"ap_bw_mhz={contract['environment']['ap_bw_mhz']}, "
            f"dtim={contract['environment']['dtim']}",
        )
    )
    checks.append(check_design_values(contract))

    # Zigbee keep_alive constants must match firmware-zigbee/main sources.
    keep_alive_values, keep_alive_pending = check_zigbee_keep_alive(root)
    keep_alive_expected = {
        name: contract["variants"][name]["keep_alive_ms"] for name in ("ZB0", "ZB1")
    }
    if keep_alive_pending:
        checks.append(
            Check("zigbee keep_alive constants", "PENDING", keep_alive_pending)
        )
    elif not keep_alive_values:
        checks.append(
            Check(
                "zigbee keep_alive constants",
                "FAIL",
                "app_main.c exists but no ZB0/ZB1 keep_alive constant was found",
            )
        )
    else:
        keep_problems = compare_maps(
            "keep_alive",
            keep_alive_values,
            keep_alive_expected,
            ["ZB0", "ZB1"],
        )
        checks.append(
            Check(
                "zigbee keep_alive constants",
                "FAIL" if keep_problems else "PASS",
                format_detail(
                    keep_problems,
                    f"ZB0={keep_alive_expected['ZB0']}ms, "
                    f"ZB1={keep_alive_expected['ZB1']}ms (source matches YAML)",
                ),
            )
        )

    checks.append(check_zigbee_cpu(root, contract))

    # 3) Zigbee header macros.
    header: dict[str, int] = {}
    header_values: dict[str, int] = {}
    try:
        header = parse_header(root / HEADER_REL)
        header_values = {
            key: header[macro] for key, macro in HEADER_MAP.items() if macro in header
        }
        header_problems = compare_maps(
            "header", header_values, expected, list(HEADER_MAP.keys())
        )
        checks.append(
            Check(
                "zigbee header macros",
                "FAIL" if header_problems else "PASS",
                format_detail(
                    header_problems,
                    f"{len(HEADER_MAP)} macros match experiment.yaml",
                ),
            )
        )
    except ConfigError as exc:
        checks.append(Check("zigbee header macros", "FAIL", str(exc)))

    gas_problems: list[str] = []
    if "EXPERIMENT_GAS_INTERVAL_MS" not in header or "EXPERIMENT_SAMPLE_INTERVAL_MS" not in header:
        gas_problems.append("sample/gas interval macros missing")
    elif header["EXPERIMENT_GAS_INTERVAL_MS"] != header["EXPERIMENT_SAMPLE_INTERVAL_MS"]:
        gas_problems.append(
            "EXPERIMENT_GAS_INTERVAL_MS "
            f"{header['EXPERIMENT_GAS_INTERVAL_MS']} != "
            f"EXPERIMENT_SAMPLE_INTERVAL_MS {header['EXPERIMENT_SAMPLE_INTERVAL_MS']}"
        )
    checks.append(
        Check(
            "gas interval == sample interval",
            "FAIL" if gas_problems else "PASS",
            format_detail(gas_problems, f"{header.get('EXPERIMENT_SAMPLE_INTERVAL_MS')} ms"),
        )
    )

    warmup_problems: list[str] = []
    if expected["warmup_samples"] != 3:
        warmup_problems.append(
            f"experiment.yaml warmup_samples={expected['warmup_samples']}, expected 3"
        )
    if header.get("EXPERIMENT_WARMUP_SAMPLES") != 3:
        warmup_problems.append(
            f"header EXPERIMENT_WARMUP_SAMPLES={header.get('EXPERIMENT_WARMUP_SAMPLES')}, expected 3"
        )
    checks.append(
        Check(
            "warmup samples == 3",
            "FAIL" if warmup_problems else "PASS",
            format_detail(warmup_problems, "3 samples = 180 s"),
        )
    )

    # 4) Zigbee sdkconfig variants.
    checks.append(
        check_zigbee_variant(
            root,
            "ZB0",
            require_pm=False,
            cpu_expected_mhz=contract["variants"]["ZB0"]["cpu_max_mhz"],
        )
    )
    checks.append(
        check_zigbee_variant(
            root,
            "ZB1",
            require_pm=True,
            cpu_expected_mhz=contract["variants"]["ZB1"]["cpu_max_mhz"],
        )
    )

    # 5) ESPHome variants.
    base = root / "firmware-esphome"
    discovered = discover_variants(root)
    chosen: dict[str, Path | None] = {}
    variant_notes: list[str] = []
    for token in ("esp0", "esp1", "esp1b"):
        path, note = choose_variant(discovered[token], base)
        chosen[token] = path
        if note:
            variant_notes.append(note)
        if path is None:
            variant_notes.append(f"{token}: missing")
    all_present = all(chosen[token] is not None for token in ("esp0", "esp1", "esp1b"))
    checks.append(
        Check(
            "esphome variants present",
            "PASS" if all_present and not variant_notes else ("PENDING" if not all_present else "FAIL"),
            "; ".join(variant_notes)
            if variant_notes
            else ", ".join(
                chosen[token].relative_to(root).as_posix()  # type: ignore[union-attr]
                for token in ("esp0", "esp1", "esp1b")
            ),
        )
    )

    esp0_policy, esp0_forbidden, _esp0_guards, _esp0_doc = check_variant_policy(
        "ESP0", chosen["esp0"], "ESP0"
    )
    checks.append(esp0_policy)
    checks.append(esp0_forbidden)

    esp1_policy, esp1_forbidden, _esp1_guards, _esp1_doc = check_variant_policy(
        "ESP1", chosen["esp1"], "ESP1"
    )
    checks.append(esp1_policy)
    checks.append(esp1_forbidden)

    esp1b_policy, _esp1b_forbidden, esp1b_guards, _esp1b_doc = check_variant_policy(
        "ESP1b", chosen["esp1b"], "ESP1b"
    )
    # ESP1b is a pilot: only its deep_sleep guard is part of the contract.
    checks.append(esp1b_guards)
    checks.append(check_esphome_cpu(root, chosen, contract))

    # 6) Generated ESPHome package: values / substitutions / entity names.
    package_values, package_problems, substitution_problems = extract_esphome_package(root)
    checks.append(
        Check(
            "esphome package structure",
            "FAIL"
            if package_problems
            else ("FAIL" if substitution_problems else "PASS"),
            format_detail(
                package_problems
                + (
                    [f"missing substitutions: {substitution_problems}"]
                    if substitution_problems
                    else []
                ),
                "one bme680, four named entities, all required substitutions",
            ),
        )
    )

    # 7) BME680 parity: Zigbee vs YAML, ESPHome vs YAML, Zigbee vs ESPHome.
    zigbee_problems = compare_maps(
        "zigbee", header_values, expected, list(HEADER_MAP.keys())
    )
    checks.append(
        Check(
            "zigbee BME680 == experiment.yaml",
            "FAIL" if zigbee_problems else "PASS",
            format_detail(
                zigbee_problems,
                f"sample={expected['sample_interval_ms']}ms, "
                f"addr=0x{expected['i2c_addr']:02X}, "
                f"heater={expected['heater_temp_c']}C/{expected['heater_duration_ms']}ms",
            ),
        )
    )

    if package_values is None:
        checks.append(
            Check(
                "esphome BME680 == experiment.yaml",
                "FAIL",
                "generated ESPHome package could not be parsed",
            )
        )
        checks.append(
            Check(
                "zigbee BME680 == esphome BME680",
                "FAIL",
                "cannot compare without a parsed ESPHome package",
            )
        )
    else:
        esphome_problems = compare_maps(
            "esphome", package_values, expected, list(ESPHOME_COMMON_KEYS)
        )
        checks.append(
            Check(
                "esphome BME680 == experiment.yaml",
                "FAIL" if esphome_problems else "PASS",
                format_detail(
                    esphome_problems,
                    f"sample={expected['sample_interval_ms']}ms, "
                    f"warmup={expected['warmup_samples']}, "
                    f"heater={expected['heater_temp_c']}C/{expected['heater_duration_ms']}ms",
                ),
            )
        )
        side_problems = compare_maps(
            "zigbee-vs-esphome",
            header_values,
            package_values,
            [key for key in ESPHOME_COMMON_KEYS if key in header_values],
        )
        checks.append(
            Check(
                "zigbee BME680 == esphome BME680",
                "FAIL" if side_problems else "PASS",
                format_detail(side_problems, "all shared BME680 parameters equal"),
            )
        )

    print_table(checks)
    fails = sum(1 for check in checks if check.status == "FAIL")
    pendings = sum(1 for check in checks if check.status == "PENDING")
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    if fails:
        print(f"RESULT: FAIL ({fails} failed, {pendings} pending) @ {timestamp}")
        return 1
    if pendings:
        print(
            f"RESULT: PENDING ({pendings} pending, 0 failed) @ {timestamp} "
            "-- artifacts owned by parallel tasks are not present yet"
        )
        return 2
    print(f"RESULT: PASS ({len(checks)} checks) @ {timestamp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())