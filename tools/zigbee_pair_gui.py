#!/usr/bin/env python3
"""Zigbee 配网监控 GUI（Tkinter）— 支持 scan/pair/status 命令交互

实时读 C5（ZB0-debug）USB-Serial/JTAG，显示配网状态；底部可发命令：
  scan   扫描周围网络（打印每网络 信道/PAN/extpan/permit）
  pair   重新触发配网
  status 查询入网状态
"""

import queue
import re
import sys
import threading
import tkinter as tk
from tkinter import scrolledtext

try:
    import serial
except ImportError:
    print("需要 pyserial：pip install pyserial", file=sys.stderr)
    sys.exit(2)

PORT = sys.argv[1] if len(sys.argv) > 1 else "COM56"
BAUD = int(sys.argv[2]) if len(sys.argv) > 2 else 115200

RE_JOINED = re.compile(r"joined: PAN (0x[0-9a-f]+) ch (\d+) short (0x[0-9a-f]+) ieee ([0-9a-f:]+)")
RE_SCAN = re.compile(r"SCAN ch=(\d+) pan=(0x[0-9a-f]+) .*permit=(\d+)")


class PairMonitor:
    def __init__(self, root):
        self.root = root
        root.title("Zigbee 配网监控 + CLI — XIAO ESP32-C5")
        root.geometry("760x600")

        # 状态灯 + 文本
        self.state_canvas = tk.Canvas(root, width=60, height=60, highlightthickness=0)
        self.state_canvas.pack(pady=(15, 5))
        self.lamp = self.state_canvas.create_oval(5, 5, 55, 55, fill="gray")
        self.state_label = tk.Label(root, text="等待数据…", font=("Segoe UI", 15, "bold"))
        self.state_label.pack()

        # 关键信息
        self.info_frame = tk.Frame(root)
        self.info_frame.pack(pady=8)
        self.info_vars = {}
        for name, label in [("ieee", "IEEE"), ("nwk", "NWK"), ("pan", "PAN"), ("ch", "信道")]:
            row = tk.Frame(self.info_frame)
            row.pack(side=tk.LEFT, padx=12)
            tk.Label(row, text=label + ":", font=("Segoe UI", 10)).pack(anchor="w")
            v = tk.StringVar(value="—")
            self.info_vars[name] = v
            tk.Label(row, textvariable=v, font=("Consolas", 11, "bold")).pack(anchor="w")

        # 日志
        self.log = scrolledtext.ScrolledText(root, height=16, font=("Consolas", 9))
        self.log.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        # 命令区：快捷按钮 + 输入框
        cmd_bar = tk.Frame(root)
        cmd_bar.pack(fill=tk.X, padx=10, pady=(0, 10))
        for name, cmd in [("扫描网络", "scan"), ("开始配网", "pair"), ("查状态", "status")]:
            tk.Button(cmd_bar, text=name, width=9, command=lambda c=cmd: self.send(c)).pack(side=tk.LEFT, padx=3)
        self.cmd_entry = tk.Entry(cmd_bar, font=("Consolas", 11))
        self.cmd_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 3))
        self.cmd_entry.bind("<Return>", lambda e: self.send_input())
        tk.Button(cmd_bar, text="发送", width=6, command=self.send_input).pack(side=tk.LEFT)

        self.q = queue.Queue()
        self.ser = None
        self.state = None
        threading.Thread(target=self._read_serial, daemon=True).start()
        self._poll_queue()

    def send(self, cmd):
        self.cmd_entry.delete(0, tk.END)
        self.cmd_entry.insert(0, cmd)
        self.send_input()

    def send_input(self):
        cmd = self.cmd_entry.get().strip()
        if not cmd:
            return
        self.cmd_entry.delete(0, tk.END)
        if self.ser:
            try:
                self.ser.write((cmd + "\r\n").encode())
                self.log.insert(tk.END, f"> {cmd}\n")
                self.log.see(tk.END)
            except Exception as e:
                self.log.insert(tk.END, f"[发送失败] {e}\n")
        else:
            self.log.insert(tk.END, "[串口未连接]\n")

    def _read_serial(self):
        while True:
            try:
                self.ser = serial.Serial(PORT, BAUD, timeout=0.2)
                break
            except Exception as e:
                self.q.put(("log", f"[上位机] 打开串口失败（{e}），重试…"))
                import time
                time.sleep(2)
        self.q.put(("log", f"[上位机] 监听 {PORT}@{BAUD}，可发 scan/pair/status"))
        while True:
            try:
                line = self.ser.readline()
            except Exception:
                import time
                time.sleep(1)
                continue
            if line:
                self.q.put(("line", line.decode("utf-8", "replace").rstrip()))

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self._append(payload)
                elif kind == "line":
                    self._handle_line(payload)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _append(self, txt):
        self.log.insert(tk.END, txt + "\n")
        self.log.see(tk.END)

    def _set_state(self, key, text, color):
        self.state = key
        self.state_canvas.itemconfig(self.lamp, fill=color)
        self.state_label.config(text=text, fg=color)

    def _handle_line(self, line):
        self._append(line)
        if "joined: PAN" in line and "ieee" in line:
            m = RE_JOINED.search(line)
            if m:
                self.info_vars["pan"].set(m.group(1))
                self.info_vars["ch"].set(m.group(2))
                self.info_vars["nwk"].set(m.group(3))
                self.info_vars["ieee"].set(":".join(m.group(4).split(":")[::-1]).upper())
            self._set_state("joined", "🎉 已入网", "green")
        elif "SCAN ch=" in line:
            m = RE_SCAN.search(line)
            if m:
                perm = "✅允许加入" if m.group(3) == "1" else "❌不允许"
                self.log.insert(tk.END, f"     → 信道{m.group(1)} PAN{m.group(2)} {perm}\n")
                self.log.see(tk.END)
        elif "left the network" in line:
            self._set_state("leave", "↩️ 离网", "red")
        elif "steering" in line or "retry" in line or "Comm failed" in line:
            self._set_state("search", "🔎 配网中（未入网）", "orange")


def main():
    root = tk.Tk()
    PairMonitor(root)
    root.mainloop()


if __name__ == "__main__":
    main()