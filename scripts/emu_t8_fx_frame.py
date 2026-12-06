"""Capture native global FX words for the SHARC stress fixture.

Run through scripts/emulib/run_emac_checked.sh. Only runtime JSON is written.
The frame_sha256 binds the 2688-byte fixture projection: native global words
at their original offsets, with all other bytes zero. Native full-frame hashes
are recorded separately; unrelated voice/header words may change between blocks.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

FRAME_BYTES = 2688
OFFSETS = tuple(range(2554, 2648, 2)) + (0xa7a,)
MAIN_BASE = 0x40000400
COPY_START, COPY_END = 0x400275a2, 0x4002760e  # includes the LEA at 0x4002760a
REQUIRED = {"native_copy_unchanged", "globals_stable", "globals_nonzero",
            "twelve_blocks", "no_faults", "no_halt"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pairs(frame):
    if len(frame) != FRAME_BYTES:
        raise ValueError("native frame must contain 2688 bytes")
    return [[offset, struct.unpack_from(">H", frame, offset)[0]] for offset in OFFSETS]


def global_frame(rows):
    """Reconstruct only the captured global words; reject omissions/duplicates."""
    if not isinstance(rows, list) or len(rows) != len(OFFSETS):
        raise ValueError("global frame requires all 48 native words")
    frame = bytearray(FRAME_BYTES)
    for offset, row in zip(OFFSETS, rows):
        if (not isinstance(row, list) or len(row) != 2 or type(row[0]) is not int
                or row[0] != offset or type(row[1]) is not int or not 0 <= row[1] <= 65535):
            raise ValueError("invalid global offset/value pair")
        struct.pack_into(">H", frame, offset, row[1])
    if not any(row[1] for row in rows if row[0] <= 2642):
        raise ValueError("zero FX parameter frame is not a native FX fixture")
    return bytes(frame)


def validate_report(report, *, main_sha256=None, stock_sha256=None, snapshot_sha256=None):
    """Validate a saved fixture and optionally bind it to the consumer's inputs."""
    if report.get("ok") is not True or report.get("blocks") != 12:
        raise ValueError("capture did not complete twelve blocks")
    if report.get("faults") != [] or report.get("halt") is not None:
        raise ValueError("capture has faults or halted")
    checks = report.get("checks", {})
    if not REQUIRED <= checks.keys() or not all(value is True for value in checks.values()):
        raise ValueError("capture validation did not pass")
    expected = dict(main_sha256=main_sha256, stock_sha256=stock_sha256,
                    snapshot_sha256=snapshot_sha256)
    for field, value in expected.items():
        actual = report.get(field)
        if not isinstance(actual, str) or not re.fullmatch(r"[0-9a-f]{64}", actual):
            raise ValueError(f"invalid {field}")
        if value is not None and actual != value:
            raise ValueError(f"mismatched {field}")
    frame = global_frame(report.get("globals"))
    if report.get("first_globals") != report["globals"]:
        raise ValueError("globals changed between the first and twelfth blocks")
    if report.get("frame_sha256") != sha(frame):
        raise ValueError("global frame hash does not match its values")
    copier = report.get("native_copy", {})
    if (copier.get("start") != COPY_START or copier.get("end_exclusive") != COPY_END
            or not re.fullmatch(r"[0-9a-f]{64}", copier.get("stock_sha256", ""))
            or copier.get("main_sha256") != copier.get("stock_sha256")):
        raise ValueError("native copy region identity failed")
    return frame


def capture_report(first, last, main, stock_main, *, stock_sha256, snapshot_sha256,
                   blocks, faults, halt):
    first_rows, rows = pairs(first), pairs(last)
    lo, hi = COPY_START - MAIN_BASE, COPY_END - MAIN_BASE
    native, stock_native = main[lo:hi], stock_main[lo:hi]
    projected = bytearray(FRAME_BYTES)
    for offset, value in rows:
        struct.pack_into(">H", projected, offset, value)
    checks = dict(native_copy_unchanged=(len(native) == hi-lo and native == stock_native),
                  globals_stable=first_rows == rows,
                  globals_nonzero=any(value for offset, value in rows if offset <= 2642),
                  twelve_blocks=blocks == 12, no_faults=faults == [], no_halt=halt is None)
    return dict(ok=all(checks.values()), main_sha256=sha(main), stock_sha256=stock_sha256,
                stock_main_sha256=sha(stock_main), snapshot_sha256=snapshot_sha256,
                blocks=blocks, faults=faults, halt=halt, globals=rows, first_globals=first_rows,
                frame_sha256=sha(projected), frame_hash_scope="global projection; other bytes zero",
                native_frame_sha256={"first": sha(first), "twelfth": sha(last)}, checks=checks,
                native_copy=dict(start=COPY_START, end_exclusive=COPY_END,
                                 main_sha256=sha(native), stock_sha256=sha(stock_native)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("build", "stock", "snapshot", "json"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    report = dict(ok=False, blocks=0, faults=[], halt=None)
    c = None
    try:
        from emu_coupled import Coupled
        stock_hash, snapshot_hash = sha(args.stock.read_bytes()), sha(args.snapshot.read_bytes())
        c = Coupled(str(args.build), str(args.snapshot), str(args.stock), dsp=False)
        c.watchdog()
        first = None
        for block in range(12):
            if not c.period():
                raise RuntimeError(c.halt or "ColdFire frame capture stopped")
            if first is None:
                first = bytes(c.last_frame)
            print(f"Native FX frame {block+1}/12, faults={len(c.faults())}", flush=True)
        report = capture_report(first, bytes(c.last_frame), c.sec3, c.stock3,
                                stock_sha256=stock_hash, snapshot_sha256=snapshot_hash,
                                blocks=c.blocks, faults=c.faults(), halt=c.halt)
        validate_report(report)
    except Exception as error:
        report.update(ok=False, error=str(error))
        if c is not None:
            report.update(blocks=c.blocks, faults=c.faults(), halt=c.halt,
                          main_sha256=sha(c.sec3))
    args.json.write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: stable native global FX frame" if report["ok"] else "FAIL: " + report["error"], flush=True)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
