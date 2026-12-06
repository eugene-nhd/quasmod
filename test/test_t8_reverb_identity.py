"""Audio and every persistent reverb word before/after the T8 cost reduction.

These independent captures were taken before register reuse was implemented.
The trace includes the whole allpass/line memory and state after every block,
including startup, a silent tail, reopening, and continuously moving controls.
Shared temporary scratch is deliberately excluded: no caller consumes it.
"""
import hashlib
import struct

import pytest

from test.test_mfx2 import RV, run_dsl, sig


CASES = {
    "full": (330, [64, 127, 127, 127, 127, 127, 64, 64],
             "548e0c538bd6e82bcf1e7b5644a159d075535a48f6ec50a5dfcb589ba50b0061",
             "88b3af6bd0e650a7d62c51bc803ac19f7397a15df3bfe28cea2f76c21dcc41ca"),
    "short_gate": (420, [10, 30, 2, 90, 20, 100, 0, 64],
                   "8f9c45f571a241286c9c88ffed83c2252d76607d43d1fe92300453b033923c17",
                   "84f528381486a02b90154f902718e71465e11ccb9381303a9891ce547a705dd4"),
    "moving": (420, [100, 30, 127, 127, 20, 100, 0, 64],
               "48e19b4f024e7c041048c7430aa2546a02b552b45eac132e3d8b7b45d1048295",
               "385a6e7eb6ed61ec3cc1a576e46b33a808c401687f3b5d35b76cba959a74c847"),
}


@pytest.mark.parametrize("name", CASES)
def test_reverb_audio_and_every_persistent_block_word_are_exact(name, monkeypatch):
    blocks, params, expected_audio, expected_state = CASES[name]
    x = sig(blocks, seed=9, rate=48000)
    if name == "short_gate":
        x[305 * 16:380 * 16] = 0
    knobs = None
    if name == "moving":
        def knobs(b):
            return [(17 * b) % 128, (7 * b) % 128, 127 if b < 300 else b % 8,
                    127 - b % 64, (3 * b) % 128, 127 - b % 48, 0, 64]
    original = RV.block
    trace = hashlib.sha256()

    def observe(p, layout):
        original(p, layout)
        # run_dsl assigns fixed state/ring addresses independently of the
        # firmware layout. Capture all touched words, including pointers.
        for address, value in sorted(p.mem.w.items()):
            if 0x102000 <= address < 0x103000 or 0x200000 <= address < 0x300000:
                trace.update(struct.pack("<II", address, value))

    monkeypatch.setattr(RV, "block", observe)
    _, steps, audio = run_dsl(RV, params, 48000, x, knobs)
    assert audio == expected_audio
    assert trace.hexdigest() == expected_state
    # Before: 23,080..23,102 instructions per 32 samples for these cases.
    # Keep the follower's per-sample memory rounding even in 40-bit mode;
    # Address/product/MIX reuse saves 2,004 instructions per frame, and
    # Retaining exact clamp constants saves another 1,472; bounded pointer
    # increments use the same ALU +1 without 608 redundant constant loads.
    # Advancing through each all-pass descriptor saves another 640.
    assert 2 * steps < 18400
