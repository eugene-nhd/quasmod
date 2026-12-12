"""0.648-t17: the slice keyboard (csrc/sampler/slice_keys.h, slc_keynotes in slice.c), compiled from the firmware C.

The owner's choice (2026-12-11), from a user's report that a 5th slice took over the keyboard's C: on a SLICE or GRID
track at SLCE NOTE the keyboard's first key ([TRIG 9], its C) plays slice 1 and each semitone up the next, whatever
the count; up to 13 slices at every octave, with more each octave moves on 12 slices. The DSP's rule, (note - C1) mod
the slices, and every note the sequencer holds stay as they are."""
import ctypes
from pathlib import Path
import subprocess

import pytest

from dnfw.perc.dsl import Prog, bits
from dnfw.sampler import live as SL
from dnfw.sampler import machines as SM
from dnfw.sampler import program as P

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def kb(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("slice-keys")
    wrapper = tmp / "keys.c"
    wrapper.write_text('#include "slice_keys.h"\n'
                       'int key_note(int m, int first, int n) { return slc_key_note(m, first, n); }\n'
                       'int key_slice(int m, int first, int n) { return slc_key_slice(m, first, n); }\n'
                       'int keys_c1(void) { return SLC_KEYS_C1; }\n')
    library = tmp / "keys.so"
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-shared", "-fPIC",
                    "-I", str(ROOT / "csrc" / "sampler"), str(wrapper), "-o", str(library)], check=True)
    lib = ctypes.CDLL(str(library))
    for f in (lib.key_note, lib.key_slice):
        f.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
        f.restype = ctypes.c_int
    assert lib.keys_c1() == SM.SLICE_NOTE_BASE     # the DSP's C1
    return lib


def dsp_slice(note, n):                            # dnfw.sampler.program.slice_bounds' NOTE rule
    return (note - SM.SLICE_NOTE_BASE) % n


FIRSTS = [60 + 12 * octave + root for octave in range(-5, 6) for root in range(12) if 0 <= 60 + 12 * octave + root <= 127]


def test_every_count_note_and_octave_plays_the_keys_slice(kb):
    for n in range(1, SM.MAX_SLICES + 1):
        for first in FIRSTS:
            for m in range(128):
                out = kb.key_note(m, first, n)
                assert 0 <= out <= 127, (n, first, m, out)
                assert dsp_slice(out, n) == kb.key_slice(m, first, n), (n, first, m, out)
                # the nearest such note in 0..127 (the lower of two as near)
                r = (SM.SLICE_NOTE_BASE + kb.key_slice(m, first, n)) % n
                below = m - (m - r) % n            # the notes at or below and at or above M that play it
                above = below if below == m else below + n
                inside = [x for x in (below, above) if 0 <= x <= 127]
                best = min(inside, key=lambda x: (abs(x - m), x))
                assert out == best, (n, first, m, out, best)


def test_the_first_key_plays_slice_1_and_each_semitone_the_next(kb):
    for n in range(1, SM.MAX_SLICES + 1):
        for first in FIRSTS:
            octave = (first - 60) // 12
            base = 0 if n <= 13 else (12 * octave) % n
            for s in range(13):                    # C up to the next C
                if first + s > 127:
                    break
                assert dsp_slice(kb.key_note(first + s, first, n), n) == (base + s) % n, (n, first, s)


def test_the_report_4_and_5_slices(kb):
    # "If i have 4 slices, they map chromatically starting C, C#, D, D#. when I add the 5th slice, it takes over C,
    # and slice 1 is now C#": the keyboard's C (48 and 60 checked) now plays slice 1 with 4 and with 5
    for c in (48, 60):
        assert [dsp_slice(kb.key_note(c + s, c, 4), 4) + 1 for s in range(13)] == [1, 2, 3, 4] * 3 + [1]
        assert [dsp_slice(kb.key_note(c + s, c, 5), 5) + 1 for s in range(13)] == [1, 2, 3, 4, 5] * 2 + [1, 2, 3]
        assert [kb.key_note(c + s, c, 4) for s in range(13)] == [c + s for s in range(13)]   # 4: the notes as before
    # v0.48's stock notes, the bug: the keyboard's C at 48 played slice 5 and C# slice 1 (the report), at 60 slice 2
    assert [dsp_slice(48 + s, 5) + 1 for s in range(5)] == [5, 1, 2, 3, 4]
    assert [dsp_slice(60 + s, 5) + 1 for s in range(5)] == [2, 3, 4, 5, 1]


def test_more_than_13_slices_reach_all_64_by_octave(kb):
    for n in (14, 16, 32, 63, 64):
        reached = set()
        for octave in range(-5, 6):
            first = 60 + 12 * octave
            if not 0 <= first <= 127:
                continue
            for s in range(13):
                if first + s <= 127:
                    reached.add(dsp_slice(kb.key_note(first + s, first, n), n))
            assert dsp_slice(kb.key_note(first, first, n), n) == (12 * octave) % n
        assert reached == set(range(n)), n


def test_a_chord_keeps_its_shape(kb):
    # every note of one key moves by the same amount (away from the ends of 0..127): a chord's notes stay distinct
    for n in range(1, SM.MAX_SLICES + 1):
        for first in FIRSTS:
            shifts = {kb.key_note(m, first, n) - m for m in range(32, 96)}
            assert len(shifts) == 1, (n, first, shifts)


@pytest.mark.parametrize("m,first,n", [(60, 60, 0), (60, 60, -3), (60, 60, 65), (128, 60, 5), (-1, 60, 5),
                                       (200, 60, 5), (60, -1, 5), (60, 128, 5)])
def test_anything_else_passes_stocks_note(kb, m, first, n):
    assert kb.key_note(m, first, n) == m


def test_the_dsp_plays_the_keys_slice(kb):
    # through the DSP program itself (slice_bounds, SLCE NOTE, SLEN 1): the region played for the key's note
    cuts = [(4 * i + 1, 4 * i + 5, 4 * i + 1) for i in range(SM.MAX_SLICES)]
    frames = cuts[-1][1]
    h = SL.Harness(0, samples=[[0.0] * frames], rates=[1.0], fmts=[0], slices=[cuts])
    program = Prog("run", mem=h.mem)
    program.i[2] = h.L.state
    h.mem.put(h.L.state + 4 * P.V["frames"], frames)
    h.mem.put(h.L.state + 4 * P.V["base"], h.mem.get(h.L.pool + 8))
    h.set(SM.SLICE_REC, 0)
    h.set(SM.SLEN_REC, 0)
    for n in (1, 4, 5, 8, 12, 13, 14, 16, 32, 63, 64):
        h.mem.put(h.L.state + 4 * P.V["nsl"], n)
        for first in (24, 48, 60, 62, 72, 120):
            for s in range(13):
                if first + s > 127:
                    break
                note = kb.key_note(first + s, first, n)
                h.mem.put(h.L.C["note"], bits(float(note)))
                P.slice_bounds(program, h.L)
                want = kb.key_slice(first + s, first, n)
                region = tuple(h.mem.get(h.L.state + 4 * P.V[key]) for key in ("lo", "hi"))
                assert region == (cuts[want][0], cuts[want][1]), (n, first, s, note, region)

