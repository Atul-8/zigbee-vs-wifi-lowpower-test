#!/usr/bin/env python3
"""PC 上位机：实时监控 XIAO ESP32-C5 (ZB0) 的 Zigbee 配网过程。

用 debug 镜像（console 走 USB-Serial/JTAG，见 sdkconfig.defaults.debug）烧录后，
本脚本读同一串口，把配网状态实时打印出来：
  - 配网开始 / steering / 重试
  - 是否发现 permit-open 的网络
  - 入网结果：IEEE / NWK(short) / PAN / 信道

用法：
    python zigbee_pair_monitor.py COM56 [波特率]

    python zigbee_pair_monitor.py COM56 115200
    python zigbee_pair_monitor.py COM56 -- once   # 只读一行就退（调试用）

非独占、增量读取：不影响 esptool / 其他串口工具插进来。
"""

import sys
import time

try:
    import serial
except ImportError:
    print("需要 pyserial：pip install pyserial", file=sys.stderr)
    sys.exit(2)

# 关键日志模式 -> (显示标签, 状态归类)
PATTERNS = [
    ("factory-new device, starting network steering", "SEARCH 配网开始（factory-new 找网）"),
    ("starting network steering", "SEARCH 开始 steering 找网"),
    ("commissioning retry", "SEARCH 配网重试（退避中）"),
    ("steering status", "SEARCH steering 结果（非成功）"),
    ("permit-join window open", "PERMIT 检测到 permit-join 窗口"),
    ("joined: PAN", "JOINED 入网成功"),
    ("rejoined stored network", "JOINED 重新加入已存网络"),
    ("left the network", "LEAVE 离网，重新加入"),
    ("no network found", "SEARCH 未找到网络"),
    ("network steering failed", "SEARCH 找网失败"),
]

STATE = {
    "SEARCH": "🔎 配网中（未入网）",
    "PERMIT": "✅ 发现可加入的网络",
    "JOINED": "🎉 已入网",
    "LEAVE": "↩️ 离网",
}


def classify(line: str):
    for needle, label in PATTERNS:
        if needle in line:
            cat = label.split(" ")[0]
            return cat, label
    return None, None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    once = "--once" in sys.argv or "once" in sys.argv
    port = args[0] if args else "COM56"
    baud = int(args[1]) if len(args) > 1 else 115200

    ser = serial.Serial(port, baud, timeout=1)
    print(f"[上位机] 监听 {port}@{baud}，Ctrl+C 退出", flush=True)
    last_state = None
    try:
        while True:
            line = ser.readline()
            if not line:
                continue
            txt = line.decode("utf-8", "replace").rstrip()
            if once:
                print(txt, flush=True)
                return
            cat, label = classify(txt)
            if cat:
                stamp = time.strftime("%H:%M:%S")
                if cat == "JOINED":
                    print(f"\n{stamp} {label}", flush=True)
                    print(f"  └─ {txt.strip()}", flush=True)
                else:
                    print(f"{stamp} {label}", flush=True)
                if cat != last_state and cat in STATE:
                    print(f"  └ 状态：{STATE[cat]}", flush=True)
                    last_state = cat
    except KeyboardInterrupt:
        print("\n[上位机] 停止", flush=True)
    finally:
        ser.close()


if __name__ == "__main__":
    main()