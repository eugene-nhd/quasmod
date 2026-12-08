"""0.648-t12: SAMP's knob (D) records LIVE locks; every other SAMP write is as before.

Owner, 2026-12-07: "I can't parameter-lock samples selection in the Digitakt engines."
The emulator proof is the gate step samp-live-lock (scripts/emu_samp_live_lock.py); these hold
the source to the one change: the stock setter's record flag, 1 for the knob turn only.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
REC = (ROOT / "csrc/sampler/rec.c").read_text()
PAGE = (ROOT / "csrc/sampler/smp_page.c").read_text()


def body(src, head):
    start = src.index(head)
    depth, i = 0, src.index("{", start)
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(head)


def test_one_setter_passes_the_record_flag_through():
    b = body(REC, "static int set_samp(int track, int value, u32 record)")
    assert "SET_VALUE(ps, SMP_SAMP_ID, (u32)value << 8, (u32)track, record, 0, 1);" in b
    assert b.count("SET_VALUE(") == 1


def test_smp_set_samp_still_records_nothing():
    assert "return set_samp(track, value, 0);" in body(REC, "int smp_set_samp(int track, int value)\n{")


def test_the_knob_turn_records():
    assert "return set_samp(track, value, 1);" in body(REC, "int smp_turn_samp(int track, int value)")
    turn = body(PAGE, "int smp_picker_turn(int track, int kind, int delta)")
    assert "smp_turn_samp(track, next)" in turn and "smp_set_samp" not in turn


def test_every_other_samp_write_is_unchanged():
    # MACHINE SEL's keep, the list's arrows and NO, the browser: all smp_set_samp (record 0)
    callers = re.findall(r"smp_(set|turn)_samp\((?!int )", REC + PAGE)
    assert callers.count("turn") == 1
    assert callers.count("set") == 7


def test_the_gate_runs_the_live_lock_step():
    gate = (ROOT / "scripts/ship_gate.py").read_text()
    assert '("samp-live-lock", "T12 SAMP turned in LIVE RECORDING' in gate
    assert '"scripts/emu_samp_live_lock.py"' in gate
    assert '"test/test_t12_samp_live_lock.py"' in gate
