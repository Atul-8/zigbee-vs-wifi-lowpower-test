#!/usr/bin/env python3
"""Generate firmware configuration artifacts from experiment.yaml.

Single source of truth
----------------------
``experiment.yaml`` at the repository root.  Nothing in this script hard-codes
measurement values; every generated value is resolved from that file.

Outputs
-------
- ``firmware-zigbee/main/experiment_config.h``
- ``firmware-esphome/packages/experiment.generated.yaml``
- ``generated/parity.json``

Usage
-----
::

    python tools/gen_configs.py            # write (idempotent, only changed files)
    python tools/gen_configs.py --check    # compare only; exit 1 on drift

The script is deterministic: the same experiment.yaml always produces the same
bytes (UTF-8, LF), so ``--check`` is a reliable CI gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import yaml

SCHEMA_VERSION = 1

EXPERIMENT_REL = Path("experiment.yaml")
HEADER_REL = Path("firmware-zigbee/main/experiment_config.h")
ESPHOME_REL = Path("firmware-esphome/packages/experiment.generated.yaml")
PARITY_REL = Path("generated/parity.json")

REQUIRED_VARIANTS = ("ZB0", "ZB1", "ESP0", "ESP1", "ESP1b")
MEASUREMENT_VARIANTS = ("ZB0", "ESP0", "ZB1", "ESP1")

OVERSAMPLING_CHOICES = (1, 2, 4, 8, 16)
IIR_CHOICES = (0, 1, 3, 7, 15, 31, 63, 127)


class ContractError(ValueError):
    """experiment.yaml violates the design contract."""


def _req(mapping: Any, key: str, ctx: str) -> Any:
    if not isinstance(mapping, dict):
        raise ContractError(f"{ctx} must be a mapping, got {type(mapping).__name__}")
    if key not in mapping:
        raise ContractError(f"missing required key: {ctx}.{key}")
    return mapping[key]


def _as_int(value: Any, ctx: str) -> int:
    if isinstance(value, bool):
        raise ContractError(f"{ctx} must be an integer, got boolean {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip(), 0)
        except ValueError:
            pass
    raise ContractError(f"{ctx} must be an integer, got {value!r}")


def _as_bool(value: Any, ctx: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ContractError(f"{ctx} must be a boolean, got {value!r}")


def _as_str(value: Any, ctx: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ContractError(f"{ctx} must be a non-empty string, got {value!r}")
    return value.strip()


def load_experiment(root: Path) -> tuple[dict[str, Any], bytes]:
    """Load and validate experiment.yaml; return (resolved contract, raw bytes)."""
    path = root / EXPERIMENT_REL
    if not path.is_file():
        raise ContractError(f"missing {EXPERIMENT_REL} under {root}")
    raw = path.read_bytes()
    try:
        doc = yaml.safe_load(raw.decode("utf-8"))
    except yaml.YAMLError as exc:
        raise ContractError(f"experiment.yaml is not valid YAML: {exc}") from exc
    return resolve_contract(doc), raw


def resolve_contract(doc: Any, source_sha256: str | None = None) -> dict[str, Any]:
    """Resolve raw YAML into the normalized contract used by all renderers."""
    schema_version = _as_int(_req(doc, "schema_version", "root"), "schema_version")
    if schema_version != SCHEMA_VERSION:
        raise ContractError(
            f"unsupported schema_version {schema_version}; expected {SCHEMA_VERSION}"
        )

    hardware = _req(doc, "hardware", "root")
    i2c = _req(hardware, "i2c", "hardware")
    supply = _req(hardware, "supply", "hardware")

    address = _as_int(_req(i2c, "address", "hardware.i2c"), "hardware.i2c.address")
    if address not in (0x76, 0x77):
        raise ContractError(
            f"hardware.i2c.address must be 0x76 or 0x77, got 0x{address:02X}"
        )

    voltage = _req(supply, "voltage_v", "hardware.supply")
    if not isinstance(voltage, (int, float)) or isinstance(voltage, bool):
        raise ContractError("hardware.supply.voltage_v must be a number")
    supply_entry = _as_str(_req(supply, "entry", "hardware.supply"), "supply.entry")
    usb_connected = _as_bool(
        _req(supply, "usb_connected", "hardware.supply"), "supply.usb_connected"
    )
    if usb_connected:
        raise ContractError(
            "hardware.supply.usb_connected must be false: the measurement protocol "
            "requires the USB data/power cable to be disconnected"
        )

    sensor = _req(doc, "sensor", "root")
    oversampling = _req(sensor, "oversampling", "sensor")
    os_temp = _as_int(
        _req(oversampling, "temperature", "sensor.oversampling"),
        "sensor.oversampling.temperature",
    )
    os_pres = _as_int(
        _req(oversampling, "pressure", "sensor.oversampling"),
        "sensor.oversampling.pressure",
    )
    os_hum = _as_int(
        _req(oversampling, "humidity", "sensor.oversampling"),
        "sensor.oversampling.humidity",
    )
    for name, value in (
        ("temperature", os_temp),
        ("pressure", os_pres),
        ("humidity", os_hum),
    ):
        if value not in OVERSAMPLING_CHOICES:
            raise ContractError(
                f"sensor.oversampling.{name} must be one of "
                f"{OVERSAMPLING_CHOICES}, got {value}"
            )

    iir_filter = _as_int(_req(sensor, "iir_filter", "sensor"), "sensor.iir_filter")
    if iir_filter not in IIR_CHOICES:
        raise ContractError(
            f"sensor.iir_filter must be one of {IIR_CHOICES}, got {iir_filter}"
        )

    heater = _req(sensor, "heater", "sensor")
    heater_enabled = _as_bool(
        _req(heater, "enabled", "sensor.heater"), "sensor.heater.enabled"
    )
    heater_temp = _as_int(
        _req(heater, "temperature_c", "sensor.heater"), "sensor.heater.temperature_c"
    )
    heater_duration = _as_int(
        _req(heater, "duration_ms", "sensor.heater"), "sensor.heater.duration_ms"
    )
    if heater_enabled and not 200 <= heater_temp <= 400:
        raise ContractError(
            f"sensor.heater.temperature_c must be 200..400, got {heater_temp}"
        )
    if not 1 <= heater_duration <= 4032:
        raise ContractError(
            f"sensor.heater.duration_ms must be 1..4032, got {heater_duration}"
        )

    warmup_samples = _as_int(
        _req(sensor, "warmup_samples", "sensor"), "sensor.warmup_samples"
    )
    sample_interval = _as_int(
        _req(sensor, "sample_interval_s", "sensor"), "sensor.sample_interval_s"
    )
    if warmup_samples < 0:
        raise ContractError("sensor.warmup_samples must be >= 0")
    if sample_interval <= 0:
        raise ContractError("sensor.sample_interval_s must be > 0")

    report = _req(doc, "report", "root")
    report_interval = _as_int(
        _req(report, "interval_s", "report"), "report.interval_s"
    )
    if report_interval <= 0:
        raise ContractError("report.interval_s must be > 0")
    report_values = _req(report, "values", "report")
    if not isinstance(report_values, list) or not report_values:
        raise ContractError("report.values must be a non-empty list")
    for value in report_values:
        _as_str(value, "report.values[]")
    report_on_change = _as_bool(
        _req(report, "on_change", "report"), "report.on_change"
    )

    measurement = _req(doc, "measurement", "root")
    window_s = _as_int(_req(measurement, "window_s", "measurement"), "measurement.window_s")
    settle_s = _as_int(
        _req(measurement, "settle_before_window_s", "measurement"),
        "measurement.settle_before_window_s",
    )
    replicates = _as_int(
        _req(measurement, "replicates", "measurement"), "measurement.replicates"
    )
    order = _req(measurement, "order", "measurement")
    if not isinstance(order, list) or not order:
        raise ContractError("measurement.order must be a non-empty list")
    order = [_as_str(item, "measurement.order[]") for item in order]
    if window_s <= 0:
        raise ContractError("measurement.window_s must be > 0")
    if replicates <= 0:
        raise ContractError("measurement.replicates must be > 0")
    expected_settle = warmup_samples * sample_interval
    if settle_s != expected_settle:
        raise ContractError(
            "measurement.settle_before_window_s must equal "
            f"warmup_samples * sample_interval_s ({expected_settle}), got {settle_s}"
        )
    unknown = sorted(set(order) - set(MEASUREMENT_VARIANTS))
    if unknown:
        raise ContractError(
            f"measurement.order contains non-matrix variants: {unknown}"
        )
    if set(order) != set(MEASUREMENT_VARIANTS):
        raise ContractError(
            "measurement.order must cover every matrix variant "
            f"{MEASUREMENT_VARIANTS}, got {sorted(set(order))}"
        )
    if len(order) != len(MEASUREMENT_VARIANTS) * replicates:
        raise ContractError(
            "measurement.order length must be variants x replicates "
            f"({len(MEASUREMENT_VARIANTS) * replicates}), got {len(order)}"
        )

    environment = _req(doc, "environment", "root")
    wifi_band = _as_str(
        _req(environment, "wifi_band", "environment"), "environment.wifi_band"
    )
    ap_channel = _as_int(
        _req(environment, "ap_channel", "environment"), "environment.ap_channel"
    )
    ap_bw_mhz = _as_int(
        _req(environment, "ap_bw_mhz", "environment"), "environment.ap_bw_mhz"
    )
    dtim = _as_int(_req(environment, "dtim", "environment"), "environment.dtim")
    ambient_c = _req(environment, "ambient_c", "environment")
    if not isinstance(ambient_c, (int, float)) or isinstance(ambient_c, bool):
        raise ContractError("environment.ambient_c must be a number")
    zigbee_channel = _as_int(
        _req(environment, "zigbee_channel", "environment"),
        "environment.zigbee_channel",
    )
    if dtim <= 0:
        raise ContractError("environment.dtim must be > 0")
    if not 1 <= ap_channel <= 13:
        raise ContractError(
            f"environment.ap_channel must be 1..13, got {ap_channel}"
        )
    if ap_bw_mhz not in (20, 40, 80, 160):
        raise ContractError(
            f"environment.ap_bw_mhz must be 20/40/80/160, got {ap_bw_mhz}"
        )
    if not 11 <= zigbee_channel <= 26:
        raise ContractError(
            f"environment.zigbee_channel must be 11..26, got {zigbee_channel}"
        )

    variants_raw = _req(doc, "variants", "root")
    if not isinstance(variants_raw, dict):
        raise ContractError("variants must be a mapping")
    missing_variants = sorted(set(REQUIRED_VARIANTS) - set(variants_raw))
    if missing_variants:
        raise ContractError(f"variants is missing: {missing_variants}")
    variants: dict[str, dict[str, Any]] = {}
    for name in REQUIRED_VARIANTS:
        entry = variants_raw[name]
        if not isinstance(entry, dict):
            raise ContractError(f"variants.{name} must be a mapping")
        variants[name] = dict(entry)

    # Zigbee poll cadence is a variant-level controlled variable.
    for name in ("ZB0", "ZB1"):
        keep_alive = _as_int(
            _req(variants[name], "keep_alive_ms", f"variants.{name}"),
            f"variants.{name}.keep_alive_ms",
        )
        if keep_alive <= 0:
            raise ContractError(f"variants.{name}.keep_alive_ms must be > 0")
        variants[name]["keep_alive_ms"] = keep_alive

    # CPU frequency boundaries are part of the single-variable discipline: the
    # baseline runs at a fixed 160 MHz, while the low-power variants may scale
    # between 40 and 160 MHz.
    for name in REQUIRED_VARIANTS:
        entry = variants[name]
        cpu_min = _as_int(
            _req(entry, "cpu_min_mhz", f"variants.{name}"),
            f"variants.{name}.cpu_min_mhz",
        )
        cpu_max = _as_int(
            _req(entry, "cpu_max_mhz", f"variants.{name}"),
            f"variants.{name}.cpu_max_mhz",
        )
        if not 10 <= cpu_min <= cpu_max <= 240:
            raise ContractError(
                f"variants.{name} CPU range must satisfy 10 <= min <= max <= 240, "
                f"got {cpu_min}..{cpu_max}"
            )
        entry["cpu_min_mhz"] = cpu_min
        entry["cpu_max_mhz"] = cpu_max

    # ESPHome policy must use the real 2026.11 component names. The legacy
    # boolean `esp32_power_management:` key is explicitly rejected so docs and
    # variants cannot copy a schema that does not load.
    for name in ("ESP0", "ESP1", "ESP1b"):
        entry = variants[name]
        if "esp32_power_management" in entry:
            raise ContractError(
                f"variants.{name} uses the legacy key 'esp32_power_management'; "
                "use 'power_management: true/false' plus "
                "'platform: esp32_power_management'"
            )
        entry["power_management"] = _as_bool(
            _req(entry, "power_management", f"variants.{name}"),
            f"variants.{name}.power_management",
        )
        entry["platform"] = _as_str(
            _req(entry, "platform", f"variants.{name}"),
            f"variants.{name}.platform",
        )
        entry["enable_light_sleep"] = _as_bool(
            _req(entry, "enable_light_sleep", f"variants.{name}"),
            f"variants.{name}.enable_light_sleep",
        )
        power_save_mode = _as_str(
            _req(entry, "power_save_mode", f"variants.{name}"),
            f"variants.{name}.power_save_mode",
        ).lower()
        if power_save_mode not in ("none", "light", "high"):
            raise ContractError(
                f"variants.{name}.power_save_mode must be none/light/high, "
                f"got {power_save_mode}"
            )
        entry["power_save_mode"] = power_save_mode

    esp0 = variants["ESP0"]
    if esp0["power_management"] or esp0["enable_light_sleep"]:
        raise ContractError("variants.ESP0 must not enable power management")
    if esp0["platform"] != "none":
        raise ContractError(
            "variants.ESP0.platform must be 'none'"
        )
    if esp0["power_save_mode"] != "none":
        raise ContractError("variants.ESP0.power_save_mode must be 'none'")

    esp1 = variants["ESP1"]
    if not esp1["power_management"] or not esp1["enable_light_sleep"]:
        raise ContractError(
            "variants.ESP1 must enable power_management and enable_light_sleep"
        )
    if esp1["platform"] != "esp32_power_management":
        raise ContractError(
            "variants.ESP1.platform must be "
            "'esp32_power_management'"
        )
    if esp1["power_save_mode"] != "light":
        raise ContractError("variants.ESP1.power_save_mode must be 'light'")

    esp1b = variants["ESP1b"]
    if esp1b["power_management"] or esp1b["enable_light_sleep"]:
        raise ContractError(
            "variants.ESP1b must not combine deep sleep with power management "
            "or light sleep"
        )
    if esp1b["platform"] != "none":
        raise ContractError(
            "variants.ESP1b.platform must be 'none'"
        )
    if not _as_bool(
        _req(esp1b, "deep_sleep", "variants.ESP1b"), "variants.ESP1b.deep_sleep"
    ):
        raise ContractError("variants.ESP1b.deep_sleep must be true")
    run_duration = _as_int(
        _req(esp1b, "run_duration_s", "variants.ESP1b"),
        "variants.ESP1b.run_duration_s",
    )
    sleep_duration = _as_int(
        _req(esp1b, "sleep_duration_s", "variants.ESP1b"),
        "variants.ESP1b.sleep_duration_s",
    )
    if run_duration <= 0 or sleep_duration <= 0:
        raise ContractError(
            "variants.ESP1b run_duration_s and sleep_duration_s must be > 0"
        )
    esp1b["run_duration_s"] = run_duration
    esp1b["sleep_duration_s"] = sleep_duration

    return {
        "schema_version": schema_version,
        "source_sha256": source_sha256,
        "hardware": {
            "board": _as_str(_req(hardware, "board", "hardware"), "hardware.board"),
            "sensor": _as_str(
                _req(hardware, "sensor", "hardware"), "hardware.sensor"
            ),
            "i2c": {
                "sda_gpio": _as_int(
                    _req(i2c, "sda_gpio", "hardware.i2c"), "hardware.i2c.sda_gpio"
                ),
                "scl_gpio": _as_int(
                    _req(i2c, "scl_gpio", "hardware.i2c"), "hardware.i2c.scl_gpio"
                ),
                "frequency_hz": _as_int(
                    _req(i2c, "frequency_hz", "hardware.i2c"),
                    "hardware.i2c.frequency_hz",
                ),
                "address": address,
            },
            "supply": {
                "voltage_v": float(voltage),
                "entry": supply_entry,
                "usb_connected": usb_connected,
            },
        },
        "sensor": {
            "mode": _as_str(_req(sensor, "mode", "sensor"), "sensor.mode"),
            "oversampling": {
                "temperature": os_temp,
                "pressure": os_pres,
                "humidity": os_hum,
            },
            "iir_filter": iir_filter,
            "heater": {
                "enabled": heater_enabled,
                "temperature_c": heater_temp,
                "duration_ms": heater_duration,
            },
            "warmup_samples": warmup_samples,
            "sample_interval_s": sample_interval,
        },
        "report": {
            "interval_s": report_interval,
            "values": list(report_values),
            "on_change": report_on_change,
        },
        "measurement": {
            "window_s": window_s,
            "settle_before_window_s": settle_s,
            "replicates": replicates,
            "order": order,
        },
        "environment": {
            "wifi_band": wifi_band,
            "ap_channel": ap_channel,
            "ap_bw_mhz": ap_bw_mhz,
            "dtim": dtim,
            "ambient_c": float(ambient_c),
            "zigbee_channel": zigbee_channel,
        },
        "variants": variants,
    }


def expected_values(contract: dict[str, Any]) -> dict[str, Any]:
    """Canonical parameter map shared by the header and ESPHome renderers."""
    sensor = contract["sensor"]
    hardware = contract["hardware"]
    sample_ms = sensor["sample_interval_s"] * 1000
    heater = sensor["heater"]
    return {
        "sample_interval_ms": sample_ms,
        "gas_interval_ms": sample_ms,  # gas resistance is read on the sample tick
        "warmup_samples": sensor["warmup_samples"],
        "i2c_sda": hardware["i2c"]["sda_gpio"],
        "i2c_scl": hardware["i2c"]["scl_gpio"],
        "i2c_hz": hardware["i2c"]["frequency_hz"],
        "i2c_addr": hardware["i2c"]["address"],
        "os_temp": sensor["oversampling"]["temperature"],
        "os_pres": sensor["oversampling"]["pressure"],
        "os_hum": sensor["oversampling"]["humidity"],
        "iir_filter": sensor["iir_filter"],
        "heater_enabled": heater["enabled"],
        "heater_temp_c": heater["temperature_c"],
        "heater_duration_ms": heater["duration_ms"],
        "report_interval_ms": contract["report"]["interval_s"] * 1000,
        "window_ms": contract["measurement"]["window_s"] * 1000,
    }


def render_header(contract: dict[str, Any]) -> str:
    v = expected_values(contract)
    lines = [
        "/*",
        " * AUTO-GENERATED, DO NOT EDIT.",
        " *",
        " * Source: experiment.yaml (schema_version: "
        f"{contract['schema_version']})",
        " * Generator: tools/gen_configs.py",
        " *",
        " * Change experiment.yaml and re-run tools/gen_configs.py; never edit",
        " * this header by hand.",
        " */",
        "#ifndef EXPERIMENT_CONFIG_H",
        "#define EXPERIMENT_CONFIG_H",
        "",
        f"#define EXPERIMENT_SAMPLE_INTERVAL_MS ({v['sample_interval_ms']})",
        f"#define EXPERIMENT_GAS_INTERVAL_MS ({v['gas_interval_ms']})",
        f"#define EXPERIMENT_WARMUP_SAMPLES ({v['warmup_samples']})",
        "",
        f"#define EXPERIMENT_I2C_SDA ({v['i2c_sda']})",
        f"#define EXPERIMENT_I2C_SCL ({v['i2c_scl']})",
        f"#define EXPERIMENT_I2C_HZ ({v['i2c_hz']})",
        f"#define EXPERIMENT_I2C_ADDR (0x{v['i2c_addr']:02X})",
        "",
        f"#define EXPERIMENT_OS_TEMP ({v['os_temp']})",
        f"#define EXPERIMENT_OS_PRES ({v['os_pres']})",
        f"#define EXPERIMENT_OS_HUM ({v['os_hum']})",
        f"#define EXPERIMENT_IIR_FILTER ({v['iir_filter']})",
        "",
        f"#define EXPERIMENT_HEATER_TEMP_C ({v['heater_temp_c']})",
        f"#define EXPERIMENT_HEATER_DUR_MS ({v['heater_duration_ms']})",
        "",
        f"#define EXPERIMENT_REPORT_INTERVAL_MS ({v['report_interval_ms']})",
        f"#define EXPERIMENT_WINDOW_MS ({v['window_ms']})",
        "",
        "#endif /* EXPERIMENT_CONFIG_H */",
        "",
    ]
    return "\n".join(lines)


def _yaml_str(value: str) -> str:
    """Quote a substitution value as a YAML double-quoted scalar."""
    return json.dumps(value, ensure_ascii=False)


def render_esphome(contract: dict[str, Any]) -> str:
    """Render the ESPHome 2026.11 package (i2c + one bme680 + substitutions)."""
    v = expected_values(contract)
    sensor = contract["sensor"]
    sample_s = sensor["sample_interval_s"]
    warmup_s = v["warmup_samples"] * sample_s
    settle_s = contract["measurement"]["settle_before_window_s"]
    window_s = contract["measurement"]["window_s"]
    report_s = contract["report"]["interval_s"]

    lines = [
        "# AUTO-GENERATED, DO NOT EDIT.",
        "#",
        "# Source: experiment.yaml (schema_version: "
        f"{contract['schema_version']})",
        "# Generator: tools/gen_configs.py",
        "# Target: ESPHome 2026.11 syntax",
        "#",
        "# This package owns i2c and the single bme680 platform. Variant files",
        "# must !include it and must not define i2c or sensor themselves.",
        "",
        "substitutions:",
        f"  exp_sample_interval: {_yaml_str(f'{sample_s}s')}",
        f"  exp_report_interval: {_yaml_str(f'{report_s}s')}",
        f"  exp_warmup_samples: {_yaml_str(str(v['warmup_samples']))}",
        f"  exp_warmup_seconds: {_yaml_str(f'{warmup_s}s')}",
        f"  exp_settle_before_window: {_yaml_str(f'{settle_s}s')}",
        f"  exp_window: {_yaml_str(f'{window_s}s')}",
        f"  exp_replicates: {_yaml_str(str(contract['measurement']['replicates']))}",
        f"  exp_i2c_sda: {_yaml_str(f'GPIO{v['i2c_sda']}')}",
        f"  exp_i2c_scl: {_yaml_str(f'GPIO{v['i2c_scl']}')}",
        f"  exp_i2c_frequency: {_yaml_str(f'{v['i2c_hz'] // 1000}kHz')}",
        f"  exp_i2c_address: {_yaml_str(f'0x{v['i2c_addr']:02X}')}",
        f"  exp_os_temperature: {_yaml_str(f'{v['os_temp']}X')}",
        f"  exp_os_pressure: {_yaml_str(f'{v['os_pres']}X')}",
        f"  exp_os_humidity: {_yaml_str(f'{v['os_hum']}X')}",
        f"  exp_iir_filter: {_yaml_str(f'{v['iir_filter']}X')}",
        f"  exp_heater_temperature: {_yaml_str(str(v['heater_temp_c']))}",
        f"  exp_heater_duration: {_yaml_str(f'{v['heater_duration_ms']}ms')}",
        f"  exp_heater_enabled: {_yaml_str('true' if v['heater_enabled'] else 'false')}",
        "",
        "i2c:",
        "  sda: ${exp_i2c_sda}",
        "  scl: ${exp_i2c_scl}",
        "  frequency: ${exp_i2c_frequency}",
        "  scan: false",
        "",
        "sensor:",
        "  - platform: bme680",
        "    address: ${exp_i2c_address}",
        "    iir_filter: ${exp_iir_filter}",
        "    update_interval: ${exp_sample_interval}",
    ]
    if v["heater_enabled"]:
        lines += [
            "    heater:",
            "      temperature: ${exp_heater_temperature}",
            "      duration: ${exp_heater_duration}",
        ]
    else:
        lines += ["    heater:"]
    lines += [
        "    temperature:",
        "      name: exp_temperature",
        "      oversampling: ${exp_os_temperature}",
        "    pressure:",
        "      name: exp_pressure",
        "      oversampling: ${exp_os_pressure}",
        "    humidity:",
        "      name: exp_humidity",
        "      oversampling: ${exp_os_humidity}",
        "    gas_resistance:",
        "      name: exp_gas_resistance",
        "",
    ]
    return "\n".join(lines)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def render_parity(
    contract: dict[str, Any],
    source_sha256: str,
    header_sha256: str,
    esphome_sha256: str,
) -> str:
    v = expected_values(contract)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/gen_configs.py",
        "source": {
            "path": EXPERIMENT_REL.as_posix(),
            "sha256": source_sha256,
        },
        "outputs": {
            HEADER_REL.as_posix(): {
                "sha256": header_sha256,
            },
            ESPHOME_REL.as_posix(): {
                "sha256": esphome_sha256,
            },
        },
        "resolved": {
            "board": contract["hardware"]["board"],
            "sensor": contract["hardware"]["sensor"],
            "i2c": {
                "sda_gpio": v["i2c_sda"],
                "scl_gpio": v["i2c_scl"],
                "frequency_hz": v["i2c_hz"],
                "address": f"0x{v['i2c_addr']:02X}",
            },
            "sample_interval_ms": v["sample_interval_ms"],
            "gas_interval_ms": v["gas_interval_ms"],
            "report_interval_ms": v["report_interval_ms"],
            "warmup_samples": v["warmup_samples"],
            "window_ms": v["window_ms"],
            "oversampling": {
                "temperature": v["os_temp"],
                "pressure": v["os_pres"],
                "humidity": v["os_hum"],
            },
            "iir_filter": v["iir_filter"],
            "heater": {
                "enabled": v["heater_enabled"],
                "temperature_c": v["heater_temp_c"],
                "duration_ms": v["heater_duration_ms"],
            },
            "environment": contract["environment"],
            "measurement": contract["measurement"],
            "variants": contract["variants"],
        },
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def build_outputs(root: Path) -> dict[Path, bytes]:
    contract, raw = load_experiment(root)
    contract["source_sha256"] = _sha256(raw)
    header = render_header(contract).encode("utf-8")
    esphome = render_esphome(contract).encode("utf-8")
    parity = render_parity(
        contract,
        source_sha256=contract["source_sha256"],
        header_sha256=_sha256(header),
        esphome_sha256=_sha256(esphome),
    ).encode("utf-8")
    return {
        HEADER_REL: header,
        ESPHOME_REL: esphome,
        PARITY_REL: parity,
    }


def write_outputs(root: Path, outputs: dict[Path, bytes]) -> list[Path]:
    written: list[Path] = []
    for rel, data in outputs.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.read_bytes() == data:
            continue
        path.write_bytes(data)
        written.append(rel)
    return written


def check_outputs(root: Path, outputs: dict[Path, bytes]) -> list[tuple[Path, str]]:
    drift: list[tuple[Path, str]] = []
    for rel, data in outputs.items():
        path = root / rel
        if not path.is_file():
            drift.append((rel, "missing"))
        elif path.read_bytes() != data:
            drift.append((rel, "content differs from generator output"))
    return drift


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate firmware config from experiment.yaml"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare only; exit 1 when a generated artifact is out of date",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: parent of tools/)",
    )
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()

    try:
        outputs = build_outputs(root)
    except ContractError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.check:
        drift = check_outputs(root, outputs)
        if drift:
            for rel, reason in drift:
                print(f"DRIFT {rel.as_posix()}: {reason}")
            print(
                "FAIL: generated artifacts are out of date; "
                "run `python tools/gen_configs.py`"
            )
            return 1
        print("PASS: generated artifacts match experiment.yaml")
        return 0

    written = write_outputs(root, outputs)
    if written:
        for rel in written:
            print(f"WROTE {rel.as_posix()}")
    else:
        print("OK: all generated artifacts already up to date")
    print(f"source: {EXPERIMENT_REL.as_posix()} sha256={_sha256((root / EXPERIMENT_REL).read_bytes())[:16]}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())