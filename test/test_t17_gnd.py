"""0.648-t17 (owner, 2026-12-09: "I want to add: GND-SIN ... GND-NOIS ...", "NEW ADDED DSPS MUST MATCH MONOMACHINE
DSP ... IN TERMS OF ACCURACY", "DO NOT CHANGE THE SOUND OF THE DSP", "ensure other machines are protected", and "I want
the FX image to be replaced with image 1 ghost").

- GND-SIN and GND-NOIS are Monomachine machines 9 and 10, machine types 22 and 23, after every type T16 had, which keep
  their numbers. Their sound is held to the Monomachine word for word by test_mnm and the gate's gnd-ref step
  (scripts/t17_gnd_ref.py) on the golden runs, which are never in the repository.
- Every other machine is T16's: each PERC voice machine's emitted code (host, init, trig, render; 42 machines) is
  T16's text, its labels renumbered; every SHARC program but PERC (the effects, DTIM's included, the sample machines,
  PING) is T16's file, byte for byte. Only PERC's type dispatch, the guard's per-type cost and floor tables and the
  two machines' own code are new.
- Both are bounded and finite at every knob's corner at the lowest and highest pitch, and from garbage state.
- MACHINE SEL's FX picture is the ghost (T17 round 2: the owner's picture, filled pupils), 28 x 28, in the
  picture area; every other logo is T16's.

The pins of what T16 had (test/data/t17/t16_pins.json) were made from the T16 tree with test/data/t17/make_pins.py.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import re

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PINS = ROOT / "test" / "data" / "t17" / "t16_pins.json"

# the ghost (T17 round 2, owner 2026-12-11, with their picture: "ITS SUPPOSED TO LOOK LIKE THIS. FILL IN THE PUPILS"):
# column words, bit r = row r from the top
GHOST = (0x3fff000, 0x3fff000, 0xfffffc0, 0xfffffc0, 0xffffff0, 0xffffff0, 0x3ffc0fc, 0x3ffc0fc, 0x0ff003c, 0x0ff003c,
         0x3ff003f, 0x3ff183f, 0xfffd8ff, 0xfffc0ff, 0xfffffff, 0xfffffff, 0x3ffffff, 0x3ffffff, 0x0ffc0fc, 0x0ffc0fc,
         0x3ff003c, 0x3ff003c, 0xfff0030, 0xfff1830, 0xfffd8c0, 0xfffc0c0, 0x3fff000, 0x3fff000)


def machine_text() -> dict[str, str]:
    """each PERC voice machine's steps as emitted on their own, labels renumbered in order of first use: SHA-256"""
    from dnfw.md import voice as V
    from dnfw.perc import live as PL
    from dnfw.perc.dsl import Prog
    L = PL.layout()
    out = {}
    for M in V.ALL:
        for step in ("host", "init", "trig", "render"):
            f = getattr(M, step, None)
            if f is None:
                continue
            p = Prog("emit", prefix="pk")
            p.spill = L.md.C["ash"]
            f(p, L.md)
            p.emit_subs()
            names: dict[str, str] = {}

            def ren(m):
                return names.setdefault(m.group(0), f"L{len(names)}")
            t = re.sub(r"wr_pk_[a-z_]+?_\d+\.", ren, p.text())
            out[f"{M.NAME}/{step}"] = hashlib.sha256(t.encode()).hexdigest()
    return out


def logos_but_fx(text: str) -> str:
    """msel_logos.h without the FX logo and T17's SWAVE logo after it (their comments, columns, enum name and table
    entries): SHA-256"""
    a = text.index("/* FX, ")
    b = text.index("};", text.index("MSEL_SWAVE[")) + 2
    rest = (text[:a] + text[b:]).replace(" MSEL_L_SWAVE,", "")
    rest = "\n".join(ln for ln in rest.splitlines() if "MSEL_FX}" not in ln and "MSEL_SWAVE}" not in ln)
    return hashlib.sha256(rest.encode()).hexdigest()


def _pins():
    return json.loads(PINS.read_text())


def test_gnd_is_types_22_and_23_after_everything_t16_had():
    from dnfw.mnm import machines as MM
    from dnfw.perc import program as PP
    from dnfw.waverider import pages
    assert MM.NAMES[8:10] == ("GND-SIN", "GND-NOIS")
    assert MM.TYPES[:10] == (6, 7, 14, 15, 16, 18, 19, 20, 22, 23)          # SWAVE's 24..26 after (test_t17_swave)
    # T16's machines keep their types and their order
    assert {t: k for t, k in PP.MNM_TYPES.items() if t < 22} == {6: 0, 7: 1, 14: 2, 15: 3, 16: 4, 18: 5, 19: 6, 20: 7}
    assert PP.MNM_TYPES[22] == 8 and PP.MNM_TYPES[23] == 9
    assert MM.LIST_NAMES["GND-SIN"] == ("GND Sin", "SIN") and MM.LIST_NAMES["GND-NOIS"] == ("GND Nois", "NOI")
    assert len(pages.MNM_KINDS) == len(MM.TYPES) == 13
    # NOIS's STON sets only the right output, which a mono voice has not: shown unused ("-")
    assert "STON" in pages.MNM_UNPORTED and pages.MNM_LONG["ST"] and pages.MNM_LONG["RED"]


def test_their_cost_and_floor():
    """the model's cost (test_perc_live holds it to the steps) and the guard's floor: FLOOR (60,000), over 1.5 x the
    worst block the emulator measured (scripts/emu_voice_costs.py --group mnmC, 2026-12-10: 35,475 and 35,481), as
    VO-6's: a floor under FLOOR would put two comparisons in every slot's floor chain (guard.FLOOR_MNM)"""
    from dnfw.perc import guard as G
    from dnfw.perc import program as PP
    assert PP.MNM_COST["GND-SIN"] == 20_000 and PP.MNM_COST["GND-NOIS"] == 28_000
    assert G.FLOOR_MNM["GND-SIN"] == G.FLOOR_MNM["GND-NOIS"] == G.FLOOR
    floors = PP.mnm_floors()
    assert floors[22] == floors[23] == G.FLOOR == 60_000
    for worst in (35_475, 35_481):
        assert worst * 3 // 2 <= G.FLOOR and worst * 5 <= G.FLOOR * 4
    # T16's floors except the VO-6 admission reserve at full settings (T19).
    assert {t: v for t, v in floors.items() if t < 22} == {6: 53300, 7: 53300, 14: 53300, 15: 53300, 16: 144000,
                                                            18: 53400, 19: 53400, 20: 53400}


def test_every_other_machine_emits_t16s_code():
    have, want = machine_text(), _pins()["machine_text"]
    assert len(want) == 168
    changed = sorted(k for k in want if have.get(k) != want[k])
    assert not changed, changed
    assert sorted(set(have) - set(want)) == [f"{n}/{s}" for n in ("GND-NOIS", "GND-SIN", "SWAVE-ENS", "SWAVE-PULS",
                                                                  "SWAVE-SAW")
                                             for s in ("host", "init", "render", "trig")]


def test_t20_sharc_files_against_t16_and_reviewed_deltas():
    """Require the original pins except for these six reviewed files.

    test_t18_mdly_eqsrr also reassembles the earlier objects, including
    the T20 pins before the T24 gain and T25 linear-address changes.
    """
    want = _pins()["sharc_files"]
    assert "mfx2.asm" in want and "ping.asm" in want and len(want) >= 30
    d = ROOT / "csrc" / "waverider" / "sharc"
    changed = sorted(n for n, h in want.items() if hashlib.sha256((d / n).read_bytes()).hexdigest() != h)
    reviewed = {
        "mfx2.asm": "34042a5bf4e60c347393370ad2b7f94a14233167d4db7c1f0852ca237cf45064",
        "mfx2.json": "5635937de3b61a15eb615ffeea44a8b09bcb2e175fc8ebd88f866d01bcc6e2ae",
        "ping.asm": "685dc7d2410b27eb5a7d3862e5059451ccc6ed48436f58d8fa3defba8311c684",
        "ping.json": "dc6d6d89943f3c4672ad2ed63ef4a42a211949335d06ed72d39150072d41e194",
        "smp.asm": "68b3b2521727e51d5578569eb3e1c1a693de053fc858be1719c7625f0a469969",
        "smp.json": "4d5bab3b4092f012e8432dd1f9aa32914a5c3ccde01e5fb6831fbe8949278a01",
    }
    assert changed == sorted(reviewed)
    assert {n: hashlib.sha256((d / n).read_bytes()).hexdigest() for n in reviewed} == reviewed


def _logo(text: str):
    m = re.search(r"static const unsigned int MSEL_FX\[(\d+)\] = \{([^}]*)\};", text)
    cols = tuple(int(w, 16) for w in re.findall(r"0x[0-9a-f]+", m.group(2)))
    e = re.search(r"\{(\d+), (\d+), (\d+), (\d+), MSEL_FX\}", text)
    return int(m.group(1)), cols, tuple(int(e.group(k)) for k in range(1, 5))


def test_the_fx_picture_is_the_ghost_and_every_other_logo_t16s():
    text = (ROOT / "csrc" / "waverider" / "msel_logos.h").read_text()
    n, cols, (x, row, w, h) = _logo(text)
    assert n == len(cols) == w == 28 and h == 28 and cols == GHOST
    assert all(c >> h == 0 for c in cols)                     # nothing below its height
    assert 0 <= x and x + w <= 47 and 7 <= row and row + h <= 44   # MACHINE SEL's picture area
    assert abs((x + w / 2) - 24) <= 1 and abs((row + h / 2) - 26) <= 1     # where the italic fx was centred
    # the ghost's shape (T17 round 2, the owner's picture, 14 x 14 cells drawn at 2 x): the head's top row x 10..17,
    # the body full width from row 12, the three feet at the hem, the eye whites dark, each pupil a lit 2 x 2 dot
    # ("pupils are too big") with dark all round it, centred on the picture's pupil
    px = lambda x2, r: cols[x2] >> r & 1
    cells = [".....BBBB.....", "...BBBBBBBB...", "..BBBBBBBBBB..", ".BBBWWBBBBWWB.", ".BBWWWWBBWWWW.",
             ".BBWWPPBBWWPP.", "BBBWWPPBBWWPPB", "BBBBWWBBBBWWBB", "BBBBBBBBBBBBBB", "BBBBBBBBBBBBBB",
             "BBBBBBBBBBBBBB", "BBBBBBBBBBBBBB", "BBBB.BBBB.BBBB", ".BB...BB...BB."]
    pupils = {(x2, r) for x0 in (11, 23) for x2 in range(x0, x0 + 2) for r in range(11, 13)}
    for r in range(h):
        for x2 in range(w):
            want = (x2, r) in pupils or cells[r // 2][x2 // 2] == "B"
            assert px(x2, r) == want, (x2, r)
    for x0 in (11, 23):                                    # dark all round each pupil
        assert not any(px(x2, r) for x2 in range(x0 - 1, x0 + 3) for r in (10, 13))
        assert not any(px(x2, r) for x2 in (x0 - 1, x0 + 2) for r in range(10, 14))
    assert logos_but_fx(text) == _pins()["msel_logos_but_fx"]


def _a(F: int) -> int:
    """the Monomachine's increment for the pitch word F (dnfw.mnm.machines: 2^(F/2048) x 0x1D22A / 2^14), x 2^24"""
    return round(2.0 ** (F / 2048) * 0x1D22A * 2 ** 10)


@pytest.mark.parametrize("which", ["SIN", "NOIS"])
def test_bounded_and_finite_at_every_corner(which):
    from dnfw.mnm import bench, gnd, rom
    if not rom.available():
        pytest.skip("needs the owner's Monomachine OS")
    M = gnd.Sin if which == "SIN" else gnd.Nois
    corners = [[0] * 8, [127] * 8, list(M.DEFAULTS)]
    corners += [[127 if j == k else M.DEFAULTS[j] for j in range(8)] for k in range(8)]
    peaks = []
    for F in (0, 0x2C00, 0x5800):
        for kn in corners:
            b = bench.Bench(M)
            out = []
            for blk in range(24):
                out += b.block(_a(F), F, kn if blk == 0 else None, blk in (0, 12))
            assert all(math.isfinite(v) and abs(v) <= 1.0 for v in out), (which, F, kn)
            peaks.append(max(abs(v) for v in out))
    assert min(peaks) > 0.01                                  # sounding at every corner


@pytest.mark.parametrize("which", ["SIN", "NOIS"])
@pytest.mark.parametrize("fill", [0xFFFFFFFF, 0x7FFFFFFF, 0x80000000, "random"])
def test_garbage_state_stays_bounded(which, fill):
    """power-on memory: every state word garbage before the first half, no init (as a slot that never had a note)"""
    import random
    from dnfw.md import core as K
    from dnfw.mnm import bench, gnd, rom
    if not rom.available():
        pytest.skip("needs the owner's Monomachine OS")
    M = gnd.Sin if which == "SIN" else gnd.Nois
    g = random.Random(17)
    b = bench.Bench(M)
    b.first = False                                           # no init: the garbage stays
    for k in range(K.NS):
        b.mem.put(b.L.md.state + 4 * (K.S0 + k), g.getrandbits(32) if fill == "random" else fill)
    out = []
    for blk in range(16):
        out += b.block(_a(0x2C00), 0x2C00, list(M.DEFAULTS) if blk == 0 else None)
    assert all(math.isfinite(v) and abs(v) <= 1.0 for v in out)
