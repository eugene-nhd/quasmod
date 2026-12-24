"""The VA synth on the ColdFire (ep/va, type 18; dnfw.va.machines): the panel is the prototype's, each
of the 40 controls sits on a stock record of the right shape, and every table indexed by machine type
knows 18. After De-Pattern's test_fascia_coldfire. The ship gate's "va", "functurn" and "slides" steps
are the behavioural evidence."""

import importlib.util
import pathlib
import struct
import sys

import pytest

from dnfw.va import machines as V

ROOT = pathlib.Path(__file__).resolve().parent.parent
STOCK_111 = ROOT / "00_Resources/00_Firmware/Digitone_II_OS1.11_dist.zip"
PROTOTYPE = ROOT.parent.parent / "synth-model/src/vasynth/params.py"
BASE, RECORDS, RECORD = 0x40000400, 0x401F7F94, 60
FINE = {208, 209, 210, 211}                 # records to 0x7ffe: the low byte is a fine step


@pytest.fixture(scope="module")
def stock():
    if not STOCK_111.exists():
        pytest.skip("Digitone II 1.11 is not in 00_Resources")
    from dnfw.cli.files import read_image
    from dnfw.firmware.load import load
    return load(read_image(STOCK_111)).container.find(3).unpack()


def record(stock, rid):
    """(page, slot, min, max, default, cc, modulation mask) of stock record RID"""
    at = RECORDS - BASE + RECORD * rid
    w = struct.unpack(">15I", stock[at:at + RECORD])
    cc = w[6] >> 16
    return w[0], w[1], w[2], w[3], w[4], None if cc == 0xFFFF else cc, w[9]


def test_the_panel_is_the_prototypes():
    if not PROTOTYPE.exists():
        pytest.skip("synth-model is not beside this worktree")
    spec = importlib.util.spec_from_file_location("va_params", PROTOTYPE)
    P = importlib.util.module_from_spec(spec)
    sys.modules["va_params"] = P            # (its dataclass looks its module up)
    spec.loader.exec_module(P)
    assert V.CONTROLS == tuple(p.name for p in P.PARAMS)
    for p in P.PARAMS:
        c = p.name
        if c in V.SPARE:                    # 2026-12-15: the FLTR envelope drives the ladder; these are spare here
            assert V.label(c) == "-" and V.LONG_NAMES[c] == "Unused" and V.DEFAULTS[c] == p.default, c
        else:
            shown = {"SPD1": "PWS1", "SPD2": "PWS2"}.get(p.short, p.short)    # t45 (va4): PWM speeds shown as PWS1/PWS2
        assert V.label(c) == shown and V.LONG_NAMES[c] == p.long and V.DEFAULTS[c] == p.default, c
        assert V.CHOICES.get(c, ()) == p.choices, c
        for v in range(p.lo, p.hi + 1):     # every value has a word, and reads back
            assert V.value(c, V.word_of(c, v)) == v, (c, v)
        if not p.choices:                   # and nothing outside the range is reached
            _r, _s, lo, top = V.SLOTS[c]
            assert (V.value(c, 0), V.value(c, 0x7FFF)) == (p.lo, p.hi), c
            assert top == p.hi - p.lo


def test_each_control_on_its_own_stock_record(stock):
    assert len({V.SLOTS[c][0] for c in V.CONTROLS}) == 40
    for c in V.CONTROLS:
        rid, slot, lo, top = V.SLOTS[c]
        page, rslot, rmin, rmax, _df, cc, mask = record(stock, rid)
        assert rslot == slot, c                            # the record's own slot
        rlo, rtop = rmin >> 8, (rmax >> 8) - (rmin >> 8)
        if c in V.TUNES:
            assert rlo <= lo and lo + top <= rlo + rtop    # a part of the record's range
        else:
            assert (rlo, rtop) == (lo, top), c
        assert (rmax == 0x7FFE) == (rid in FINE)
        assert (mask == 0) == (c in V.NO_LFO), c
        if page == 0:                                      # FM Tone's, beside a WaveTone sound's own
            assert V.FM_SLOT_FIRST <= slot <= V.FM_SLOT_LAST and c not in V.CC
            assert any(a <= rid <= b for a, b in V.FM_OWNED)
        else:
            assert page == 1 and 238 <= rid <= 262 and 25 <= slot <= 49 and cc == V.CC.get(c), c


def test_fm_owned_is_exactly_fm_tones_records_on_slots_50_to_64(stock):
    on = sorted(r for r in range(321) if record(stock, r)[0] == 0
                and V.FM_SLOT_FIRST <= record(stock, r)[1] <= V.FM_SLOT_LAST)
    assert on == sorted(r for a, b in V.FM_OWNED for r in range(a, b + 1))


def test_every_choice_is_reachable_and_its_detent_lands_on_it():
    for c, names in V.CHOICES.items():
        _rid, _slot, lo, top = V.SLOTS[c]
        for o in range(len(names)):
            assert V.value(c, V.rep_word(c, o)) == o
        assert {V.value(c, (lo + v) << 8) for v in range(top + 1)} == set(range(len(names)))


def test_coldfire_type_18():
    from dnfw.waverider import coldfire as CF
    from dnfw.waverider import pages as P
    assert V.TYPE == 18 and V.TYPE in CF.NEW_TYPES and CF.TYPES_LAST == P.TYPES_LAST == 21
    assert CF.MACHINE_NAMES[V.TYPE] == (V.LONG, V.SHORT)
    lst = list(CF.LIST_NEW)
    # quasmod: no Machinedrum or Monomachine machines; the VA after the stock synths (SWARMER, 3), before the samples
    assert lst.index(V.TYPE) == lst.index(3) + 1 == lst.index(8) - 1
    assert not CF.SAMPLER_FIRST <= V.TYPE <= CF.SAMPLER_LAST                      # the synth group: no divider
    assert f"cmpi.l  #{V.TYPE},%d0" in CF.SHIMS and f"cmpi.l  #{V.TYPE},%d3" in CF.SHIMS2


def test_header_names_and_tables():
    from dnfw.waverider import pages as P
    hdr = P.c_header()
    assert f"#define WR_KINDS {P.TYPES_LAST - 4}" in hdr and f"#define VA_KIND {V.KIND}" in hdr
    assert "#define VA_PAGES 6" in hdr and "#define VA_N 40" in hdr
    # VA4 (this firmware's VA) names the stock records it borrows too: Multimode TYPE (38) .. the VA's own (to 262);
    # 2026-12-24: FX BR SRR OVER (301 302 304) keep stock's names, VA4's FX page being stock's
    from dnfw.va4 import layout as L4
    assert "#define WR_NAMED_LO 38" in hdr and f"#define WR_NAMED_HI {max(P.va_named())}" in hdr
    assert not {301, 302, 304} & set(P.va_named())
    named = P.va_named()
    assert named == {**{V.SLOTS[c][0]: (V.LONG_NAMES[c], V.label(c)) for c in V.CONTROLS},
                     **{r: (lo, sh) for r, (sh, lo) in L4.NAMES.items()}}
    assert all(len(sh) <= 5 and len(lo) <= 18 for sh, lo in L4.NAMES.values())
    src = P.source(0x46AC0000)
    assert "va_descriptors:" in src and all(f"va_title_{k}:" in src for k in range(6))


def test_dsp_lookup():
    from dnfw.waverider import dsp
    t = struct.unpack(f"<{dsp.MACHINE_TYPES + 1}I", dsp.lookup16())
    assert dsp.MACHINE_TYPES >= V.TYPE + 1 and t[1 + V.TYPE] == dsp.SMP_ENGINE_SLOT
    assert V.TYPE not in dsp.SMP_TYPES and V.TYPE not in dsp.MNM_TYPES


def test_slides_rows():
    from dnfw import slides as SL
    assert set(SL.VA_SLIDE) == {V.SLOTS[c][1] for c in V.CONTROLS if not V.is_choice(c)}
    assert len(SL.VA_STEP) == len(V.CHOICES) == 10 and not set(SL.VA_SLIDE) & set(SL.VA_STEP)


def test_env2_page_places():
    """2026-12-18: the ENV2 page holds ATK DEC on A B and DST DEP on G H (A4's places), the rest empty: each control in
    one place, and the empty places are record 0 in the page descriptors"""
    from dnfw.waverider import pages as P
    pl = V.place()
    assert len(pl) == 8 * len(V.PAGES) and sorted(j for j in pl if j >= 0) == list(range(40))
    assert [V.CONTROLS[j] if j >= 0 else None for j in pl[40:]] == ["ATK2", "DEC2", None, None, None, None, "DST2", "DEP2"]
    assert "va_place" in V.c_header() and "va_place};" in P.MACH_C
    src = P.source(0x46AC0000)
    assert f"    .long {V.SLOTS['ATK2'][0]}, {V.SLOTS['DEC2'][0]}, 0, 0, 0, 0, {V.SLOTS['DST2'][0]}, {V.SLOTS['DEP2'][0]}" in src
