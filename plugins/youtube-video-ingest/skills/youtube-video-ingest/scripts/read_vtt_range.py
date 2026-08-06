#!/usr/bin/env python3
# Standard library only, but run it from the plugin root like the other scripts:
# uv run --locked skills/<skill>/scripts/<script>.py
"""Print cues overlapping a time range from a WebVTT subtitle file."""

from __future__ import annotations

import argparse
import re
import sys

from pathlib import Path


TIMING = re.compile(
    r"^(?P<start>(?:\d{2}:)?\d{2}:\d{2}[.,]\d{3})\s+-->\s+"
    r"(?P<end>(?:\d{2}:)?\d{2}:\d{2}[.,]\d{3})"
)
TAG = re.compile(r"<[^>]+>")


def seconds(value: str) -> float:
    value = value.strip().replace(",", ".")
    parts = value.split(":")
    if len(parts) == 2:
        hours = 0
        minutes, tail = parts
    elif len(parts) == 3:
        hours, minutes, tail = parts
    else:
        raise ValueError(f"Invalid timestamp: {value}")
    if "." in tail:
        secs, millis = tail.split(".", 1)
    else:
        secs, millis = tail, "0"
    return int(hours) * 3600 + int(minutes) * 60 + int(secs) + int(millis[:3].ljust(3, "0")) / 1000


def cues(text: str):
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        match = TIMING.match(lines[index].strip())
        if not match:
            index += 1
            continue
        start_text, end_text = match.group("start"), match.group("end")
        index += 1
        payload: list[str] = []
        while index < len(lines) and lines[index].strip():
            payload.append(lines[index].strip())
            index += 1
        clean = " ".join(TAG.sub("", part) for part in payload).strip()
        if clean:
            yield seconds(start_text), seconds(end_text), start_text.replace(",", "."), clean


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vtt", help="Path to a WebVTT file")
    parser.add_argument("--start", default="00:00:00", help="Inclusive start timestamp")
    parser.add_argument("--end", help="Exclusive end timestamp")
    args = parser.parse_args()

    path = Path(args.vtt)
    if not path.is_file():
        print(f"error: VTT file not found: {path}", file=sys.stderr)
        return 1
    try:
        lower = seconds(args.start)
        upper = seconds(args.end) if args.end else float("inf")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if upper <= lower:
        print("error: --end must be later than --start", file=sys.stderr)
        return 1

    for cue_start, cue_end, label, text in cues(path.read_text(encoding="utf-8-sig")):
        if cue_end > lower and cue_start < upper:
            print(f"[{label}] {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
