#!/usr/bin/env python3
"""firmware-esphome 静态一致性检查（不需要 ESPHome 也能跑）。

它做三件事：
 1. 用 PyYAML 解析 variants/*.yaml、common/base.yaml、packages/experiment.generated.yaml，
    解析 !include（按 ESPHome 的包语义做递归合并）与 !secret（替换为占位符）。
 2. 断言三个计量变体（ESP0 / ESP1 / ESP1b）的受控变量：
    - ESP0 vs ESP1 的差异只允许出现在 wifi.power_save_mode 与 esp32_power_management
      （esphome.name / friendly_name 属于设备身份，单独豁免并打印）。
    - ESP0 vs ESP1b 的差异只允许出现在 esphome.name / friendly_name 与 deep_sleep。
    - 三个变体都没有 logger / web_server / ota。
    - BME680 参数与生成包一致，且等于 experiment.yaml 契约值。
 3. 扫描全部 YAML 源文本，确保 sensor / i2c / bme680 只出现在生成包里。

注意：这里的合并语义是 ESPHome packages 的近似实现（dict 深合并、list 拼接、
标量由更靠后的来源覆盖；主配置优先级最高）。真正的权威校验是
`esphome config <variant>`；本脚本用于在没有 ESPHome 的机器上也能守住受控变量。

用法：python scripts/check_variants.py [--root .] [--verbose]
退出码：0 = 全部通过；1 = 有断言失败。
"""

from __future__ import annotations

import argparse
import copy
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml

# ---------------------------------------------------------------------------
# YAML 载入：支持 !include（ESPHome package）与 !secret 占位
# ---------------------------------------------------------------------------


def _loader_class(base_dir: Path) -> type[yaml.SafeLoader]:
    class Loader(yaml.SafeLoader):
        pass

    def _include(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
        target = (base_dir / loader.construct_scalar(node)).resolve()
        return load_yaml(target)

    def _secret(loader: yaml.SafeLoader, node: yaml.Node) -> str:
        return "!secret:" + loader.construct_scalar(node)

    Loader.add_constructor("!include", _include)
    Loader.add_constructor("!secret", _secret)
    return Loader


def load_yaml(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.load(fh, Loader=_loader_class(path.parent))


def load_variant(path: Path) -> dict[str, Any]:
    """载入变体并按 ESPHome packages 语义合并（主配置优先级最高）。"""
    raw = load_yaml(path)
    packages = raw.pop("packages", {}) or {}
    merged: dict[str, Any] = {}
    for name, pkg in packages.items():
        if not isinstance(pkg, dict):
            raise AssertionError(f"{path.name}: package {name!r} 必须是 mapping")
        merged = merge_config(merged, pkg)
    return merge_config(merged, raw)


_SUBST_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


def apply_substitutions(cfg: dict[str, Any]) -> dict[str, Any]:
    """按 ESPHome 的 ${name} 语义展开；未定义的名字原样保留。"""
    subs = {str(k): str(v) for k, v in (cfg.get("substitutions") or {}).items()}

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, str):
            out = node
            for _ in range(10):
                new = _SUBST_RE.sub(
                    lambda m, subs=subs: subs.get(m.group(1), m.group(0)), out
                )
                if new == out:
                    break
                out = new
            return out
        return node

    return walk(cfg)


def merge_config(base: Any, override: Any) -> Any:
    """ESPHome 包合并语义的近似：dict 深合并 / list 拼接 / 其余取后者。"""
    if isinstance(base, dict) and isinstance(override, dict):
        out = copy.deepcopy(base)
        for key, val in override.items():
            out[key] = merge_config(out[key], val) if key in out else copy.deepcopy(val)
        return out
    if isinstance(base, list) and isinstance(override, list):
        return copy.deepcopy(base) + copy.deepcopy(override)
    return copy.deepcopy(override)


# ---------------------------------------------------------------------------
# 断言辅助
# ---------------------------------------------------------------------------

FAILURES: list[str] = []
PASSES: list[str] = []
VERBOSE = False


def check(cond: bool, ok_msg: str, fail_msg: str) -> None:
    if cond:
        PASSES.append(ok_msg)
        if VERBOSE:
            print(f"  ok   {ok_msg}")
    else:
        FAILURES.append(fail_msg)
        print(f"  FAIL {fail_msg}")


def get_path(cfg: dict[str, Any], *keys: str) -> Any:
    cur: Any = cfg
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _as_int(value: Any) -> int | None:
    """把 YAML 里的十进制/十六进制数值（int 或字符串）统一成 int。"""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            return None
    return None


def diff_paths(a: Any, b: Any, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """返回 a/b 的叶子级差异路径（list 视为整体比较）。"""
    if isinstance(a, dict) and isinstance(b, dict):
        out: list[tuple[str, ...]] = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(prefix + (key,))
            else:
                out.extend(diff_paths(a[key], b[key], prefix + (key,)))
        return out
    if isinstance(a, list) and isinstance(b, list):
        return [] if a == b else [prefix]
    return [] if a == b else [prefix]


# ---------------------------------------------------------------------------
# 主检查
# ---------------------------------------------------------------------------

VARIANTS = {
    "esp0": "variants/esp0-baseline.yaml",
    "esp1": "variants/esp1-light-sleep.yaml",
    "esp1b": "variants/esp1b-deep-sleep.yaml",
    "debug": "variants/debug-usb-logs.yaml",
}
MEASURED = ("esp0", "esp1", "esp1b")

IDENTITY_PATHS = {("esphome", "name"), ("esphome", "friendly_name")}


def check_package_contract(pkg: dict[str, Any]) -> None:
    print("[1] 生成包 packages/experiment.generated.yaml 契约")
    i2c = get_path(pkg, "i2c") or {}
    check(i2c.get("sda") == "GPIO10", "i2c.sda = GPIO10", f"i2c.sda 期望 GPIO10，实际 {i2c.get('sda')!r}")
    check(i2c.get("scl") == "GPIO9", "i2c.scl = GPIO9", f"i2c.scl 期望 GPIO9，实际 {i2c.get('scl')!r}")
    check(
        i2c.get("frequency") == "100kHz",
        "i2c.frequency = 100kHz",
        f"i2c.frequency 期望 100kHz，实际 {i2c.get('frequency')!r}",
    )

    sensors = pkg.get("sensor") or []
    check(len(sensors) == 1, "生成包恰好 1 个 sensor（bme680）", f"生成包 sensor 数量 {len(sensors)} != 1")
    if len(sensors) != 1:
        return
    s = sensors[0]
    check(s.get("platform") == "bme680", "sensor.platform = bme680", f"platform 期望 bme680，实际 {s.get('platform')!r}")
    check(_as_int(s.get("address")) == 0x76, "bme680.address = 0x76", f"address 期望 0x76，实际 {s.get('address')!r}")
    check(
        s.get("update_interval") == "60s",
        "bme680.update_interval = 60s",
        f"update_interval 期望 60s，实际 {s.get('update_interval')!r}",
    )
    check(s.get("iir_filter") == "3X", "bme680.iir_filter = 3X", f"iir_filter 期望 3X，实际 {s.get('iir_filter')!r}")
    heater = s.get("heater") or {}
    check(
        _as_int(heater.get("temperature")) == 320,
        "bme680.heater.temperature = 320",
        f"heater.temperature 期望 320，实际 {heater.get('temperature')!r}",
    )
    check(
        heater.get("duration") == "150ms",
        "bme680.heater.duration = 150ms",
        f"heater.duration 期望 150ms，实际 {heater.get('duration')!r}",
    )
    want_os = {"temperature": "8X", "pressure": "4X", "humidity": "4X"}
    for key, want in want_os.items():
        got = (s.get(key) or {}).get("oversampling")
        check(got == want, f"bme680.{key}.oversampling = {want}", f"{key}.oversampling 期望 {want}，实际 {got!r}")
    check("gas_resistance" in s, "bme680 含 gas_resistance 实体", "bme680 缺少 gas_resistance 实体")
    check("name" in (s.get("temperature") or {}), "bme680 实体带 name", "bme680 温度实体缺少 name")


def check_variant(name: str, cfg: dict[str, Any], pkg: dict[str, Any], raw_text: str) -> None:
    print(f"[2] 变体 {name}")
    esp32 = get_path(cfg, "esp32") or {}
    check(esp32.get("board") == "seeed_xiao_esp32c5", "esp32.board = seeed_xiao_esp32c5", f"esp32.board 期望 seeed_xiao_esp32c5，实际 {esp32.get('board')!r}")
    check(esp32.get("flash_size") == "8MB", "esp32.flash_size = 8MB", f"esp32.flash_size 期望 8MB，实际 {esp32.get('flash_size')!r}")
    check(esp32.get("cpu_frequency") == "160MHz", "esp32.cpu_frequency = 160MHz", f"esp32.cpu_frequency 期望 160MHz，实际 {esp32.get('cpu_frequency')!r}")
    check(get_path(esp32, "framework", "type") == "esp-idf", "esp32.framework.type = esp-idf", f"framework.type 期望 esp-idf，实际 {get_path(esp32, 'framework', 'type')!r}")
    # 2026.11：sdkconfig_options 在 framework: 下（esp32: 顶层写法会被判为无效选项）
    sdk = get_path(esp32, "framework", "sdkconfig_options") or {}
    for opt in ("CONFIG_SOC_WIFI_HE_SUPPORT", "CONFIG_ESP_WIFI_11AX_SUPPORT", "CONFIG_SOC_WIFI_SUPPORT_5G"):
        check(sdk.get(opt) == "y", f"sdkconfig {opt} = y", f"sdkconfig 缺少 {opt}=y（实际 {sdk.get(opt)!r}）")
    check("sdkconfig_options" not in esp32, "sdkconfig_options 不在 esp32 顶层", "sdkconfig_options 写在 esp32 顶层（2026.11 无效，必须在 framework 下）")

    wifi = get_path(cfg, "wifi") or {}
    check(str(wifi.get("ssid", "")).startswith("!secret:"), "wifi.ssid 来自 !secret", f"wifi.ssid 未使用 !secret：{wifi.get('ssid')!r}")
    check(wifi.get("fast_connect") is True, "wifi.fast_connect = true", f"wifi.fast_connect 期望 true，实际 {wifi.get('fast_connect')!r}")
    check(wifi.get("reboot_timeout") == "0s", "wifi.reboot_timeout = 0s", f"wifi.reboot_timeout 期望 0s，实际 {wifi.get('reboot_timeout')!r}")
    check("output_power" not in wifi, "wifi.output_power 未设置（用默认）", "wifi.output_power 被显式设置，破坏受控变量")

    api = get_path(cfg, "api") or {}
    check(api.get("reboot_timeout") == "0s", "api.reboot_timeout = 0s", f"api.reboot_timeout 期望 0s，实际 {api.get('reboot_timeout')!r}")
    check("encryption" not in api, "api 未启用加密", "api 启用了加密（三个计量变体必须一致关闭）")

    if name != "debug":
        for banned in ("logger", "web_server", "ota"):
            check(banned not in cfg, f"无 {banned} 组件", f"计量变体出现禁止组件：{banned}")
        check("sensor" not in raw_text and "i2c:" not in raw_text, "变体文件本身不定义 sensor/i2c", "变体文件里出现 sensor/i2c，参数会漂移")

    # BME680 / i2c 必须与生成包逐字段一致（变体不得覆盖）
    check(get_path(cfg, "i2c") == get_path(pkg, "i2c"), "i2c 与生成包一致", f"i2c 被变体改写：{get_path(cfg, 'i2c')!r} != {get_path(pkg, 'i2c')!r}")
    check(get_path(cfg, "sensor") == get_path(pkg, "sensor"), "sensor(BME680) 与生成包一致", "sensor 列表被变体改写，BME680 参数漂移")


def main() -> int:
    global VERBOSE
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    VERBOSE = args.verbose
    root = Path(args.root).resolve()
    os.chdir(root)

    pkg_path = root / "packages/experiment.generated.yaml"
    if not pkg_path.exists():
        print(f"FAIL 缺少生成包 {pkg_path}（应由 umbrella tools/gen_configs.py 生成）")
        return 1
    pkg = apply_substitutions(load_yaml(pkg_path))
    check_package_contract(pkg)

    cfgs: dict[str, dict[str, Any]] = {}
    for name, rel in VARIANTS.items():
        path = root / rel
        if not path.exists():
            check(False, "", f"缺少变体文件 {rel}")
            continue
        cfgs[name] = apply_substitutions(load_variant(path))
        check_variant(name, cfgs[name], pkg, path.read_text(encoding="utf-8"))

    print("[3] 变体间差异审计")
    if all(k in cfgs for k in ("esp0", "esp1")):
        d01 = diff_paths(cfgs["esp0"], cfgs["esp1"])
        allowed = {("wifi", "power_save_mode"), ("power_management",)} | IDENTITY_PATHS
        extra = [p for p in d01 if p not in allowed]
        missing = [p for p in allowed - IDENTITY_PATHS if p not in d01]
        check(not extra, "ESP0 vs ESP1 无额外差异", f"ESP0/ESP1 出现非受控差异：{['.'.join(p) for p in extra]}")
        check(not missing, "ESP0 vs ESP1 差异项齐全", f"ESP0/ESP1 缺少预期差异：{['.'.join(p) for p in missing]}")
        print("     ESP0 vs ESP1 差异路径：" + ", ".join(".".join(p) for p in d01))

        check(get_path(cfgs["esp0"], "wifi", "power_save_mode") == "none", "ESP0 wifi.power_save_mode = none", f"ESP0 power_save_mode 期望 none，实际 {get_path(cfgs['esp0'], 'wifi', 'power_save_mode')!r}")
        check("power_management" not in cfgs["esp0"], "ESP0 无 power_management", "ESP0 不应有 power_management")

        pm_list = get_path(cfgs["esp1"], "power_management") or []
        pm = pm_list[0] if isinstance(pm_list, list) and pm_list else {}
        check(isinstance(pm_list, list) and len(pm_list) == 1, "ESP1 power_management 是 1 个平台的列表", f"ESP1 power_management 结构异常：{pm_list!r}")
        check(pm.get("platform") == "esp32_power_management", "ESP1 power_management.platform = esp32_power_management", f"ESP1 platform 期望 esp32_power_management，实际 {pm.get('platform')!r}")
        check(get_path(cfgs["esp1"], "wifi", "power_save_mode") == "light", "ESP1 wifi.power_save_mode = light", f"ESP1 power_save_mode 期望 light，实际 {get_path(cfgs['esp1'], 'wifi', 'power_save_mode')!r}")
        check(pm.get("enable_light_sleep") is True, "ESP1 enable_light_sleep = true", f"ESP1 enable_light_sleep 期望 true，实际 {pm.get('enable_light_sleep')!r}")
        check(pm.get("min_frequency") == "40MHz", "ESP1 min_frequency = 40MHz", f"ESP1 min_frequency 期望 40MHz，实际 {pm.get('min_frequency')!r}")
        check(pm.get("max_frequency") == "160MHz", "ESP1 max_frequency = 160MHz", f"ESP1 max_frequency 期望 160MHz，实际 {pm.get('max_frequency')!r}")
        check("esp32_power_management" not in cfgs["esp1"], "ESP1 未使用无效的顶层 esp32_power_management 键", "ESP1 出现顶层 esp32_power_management 键（2026.11 无效）")

    if all(k in cfgs for k in ("esp0", "esp1b")):
        d0b = diff_paths(cfgs["esp0"], cfgs["esp1b"])
        allowed_b = IDENTITY_PATHS | {("deep_sleep",)}
        extra_b = [p for p in d0b if p not in allowed_b]
        check(not extra_b, "ESP0 vs ESP1b 无额外差异", f"ESP0/ESP1b 出现非受控差异：{['.'.join(p) for p in extra_b]}")
        print("     ESP0 vs ESP1b 差异路径：" + ", ".join(".".join(p) for p in d0b))
        ds = get_path(cfgs["esp1b"], "deep_sleep") or {}
        check(ds.get("run_duration") == "10s", "ESP1b deep_sleep.run_duration = 10s", f"run_duration 期望 10s，实际 {ds.get('run_duration')!r}")
        check(ds.get("sleep_duration") == "50s", "ESP1b deep_sleep.sleep_duration = 50s", f"sleep_duration 期望 50s，实际 {ds.get('sleep_duration')!r}")
        check("deep_sleep" not in cfgs["esp0"], "ESP0 无 deep_sleep", "ESP0 不应有 deep_sleep")

    if "debug" in cfgs:
        lg = get_path(cfgs["debug"], "logger") or {}
        check(bool(lg), "debug 变体启用 logger", "debug 变体应启用 logger")
        check(lg.get("hardware_uart") == "USB_SERIAL_JTAG", "debug logger.hardware_uart = USB_SERIAL_JTAG", f"debug logger.hardware_uart 期望 USB_SERIAL_JTAG，实际 {lg.get('hardware_uart')!r}")
        check("deep_sleep" not in cfgs["debug"] and "power_management" not in cfgs["debug"], "debug 变体不带功耗策略", "debug 变体不应带 deep_sleep / power_management")

    print("[4] 源文本扫描：web_server / ota / logger / sensor 只出现在允许的位置")
    for rel in [*VARIANTS.values(), "common/base.yaml", "packages/experiment.generated.yaml"]:
        path = root / rel
        text = path.read_text(encoding="utf-8")
        stripped = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
        for banned in ("web_server:", "ota:"):
            check(banned not in stripped, f"{rel} 无 {banned}", f"{rel} 出现 {banned}")
        if rel != VARIANTS["debug"]:
            check("logger:" not in stripped, f"{rel} 无 logger:", f"{rel} 出现 logger:")
        if rel != "packages/experiment.generated.yaml":
            check("platform: bme680" not in stripped, f"{rel} 不含 bme680 平台", f"{rel} 出现 platform: bme680（应只在生成包）")
            check(not stripped.lstrip().startswith("sensor:"), f"{rel} 不含顶层 sensor:", f"{rel} 出现顶层 sensor:")

    total = len(PASSES) + len(FAILURES)
    print(f"\n结果：{len(PASSES)}/{total} 通过，{len(FAILURES)} 失败")
    if FAILURES:
        print("\n失败明细：")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("PASS: 全部受控变量断言通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())