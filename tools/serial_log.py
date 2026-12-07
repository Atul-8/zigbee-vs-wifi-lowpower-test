#!/usr/bin/env python3
"""Incremental, non-exclusive serial logger.

Reads a serial port line/block-wise and appends to a file, flushing after every
read so bytes are on disk immediately. A reader can be killed and restarted
without losing what was already flushed.

Usage:
    python tools/serial_log.py COM39 115200 out.log --seconds 600
"""
import argparse
import sys
import time

import serial


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("baud", type=int)
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=0.0)
    ap.add_argument("--timeout", type=float, default=0.5)
    args = ap.parse_args()

    s = serial.Serial(args.port, args.baud, timeout=args.timeout)
    deadline = time.time() + args.seconds if args.seconds > 0 else None
    written = 0
    with open(args.out, "ab") as f:
        while True:
            if deadline is not None and time.time() >= deadline:
                break
            data = s.read(4096)
            if data:
                f.write(data)
                f.flush()
                written += len(data)
    s.close()
    print(f"serial_log done: {written} bytes -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())