"""VA4's 20 A4 settings: where each is stored, its range, and how it reaches the DSP. The one table the converter
(dnfw.va4.a4 / sound_file), the DSP program, the ColdFire hook and the pages read (notes/VA4.md, LAYOUT and BATCH 1).

Storage: a borrowed DN2 setting (one the A4 has no use for) on a VA4 sound. A word in RAM is value << 8 | fine: the
knob's value is the high byte ("hi"); the low byte ("lo", the fine byte) holds a second, hidden value. Stock's save,
load and copies keep both bytes (notes/VA4.md, emulator 2026-12-20).

To the DSP: each block the ColdFire hook (VA4 voices only) copies the 16 frame-side values into the LOW bytes of 16 of
the VA's own frame words (CARRIERS: the DSP masks those low bytes off the controls), and writes NEUTRAL into the 8
borrowed frame words, so stock's DSP (FLTR delay, base-width, AMP delay/hold, bit/sample-rate reduction, overdrive) never
sees VA4's values. The LFO B settings (on LFO3's records) never reach the DSP: the ColdFire uses them.
"""
from __future__ import annotations

from dataclasses import dataclass

SHAPES = ("LIN", "LIN.R", "EXP", "EXP.R", "XA.L", "XA.LR", "XX", "XX.R", "FA.L", "FA.LR", "FA.X", "FA.XR")  # the A4's 12
NONE = 0x60                                      # the A4's "no destination"


@dataclass(frozen=True)
class X:
    name: str               # the A4's name (page label: LABEL)
    slot: int               # the borrowed DN2 setting's slot (live sound + 0x14 + 2 slot)
    half: str               # "hi" (the knob's byte) or "lo" (the hidden byte)
    kind: str               # "knob" 0..127, "bip" 0..127 with 0 at 64, "shape" SHAPES' index, "dest" an A4 routing number
    default: int            # the A4's init sound's value (as stored)
    side: str               # "dsp" (carried in the frame) or "cf" (ColdFire only)


EXTRAS = (
    X("ENVF DEP A", 70, "hi", "bip", 64, "dsp"), X("ENVF SHP", 70, "lo", "shape", 2, "dsp"),
    X("ENVF DEP B", 76, "hi", "bip", 64, "dsp"), X("ENVF LEN", 76, "lo", "knob", 0, "dsp"),
    X("ENV2 SUS", 77, "hi", "knob", 64, "dsp"), X("ENVF DST A", 77, "lo", "dest", NONE, "dsp"),
    X("ENV2 REL", 80, "hi", "knob", 8, "dsp"), X("ENVF DST B", 80, "lo", "dest", NONE, "dsp"),
    X("ENV2 DEP B", 82, "hi", "bip", 64, "dsp"), X("ENV2 SHP", 82, "lo", "shape", 2, "dsp"),
    X("VIB SPD", 95, "hi", "knob", 32, "dsp"), X("ENV2 LEN", 95, "lo", "knob", 0, "dsp"),
    X("VIB DEP", 96, "hi", "knob", 0, "dsp"), X("ENV2 DST B", 96, "lo", "dest", NONE, "dsp"),
    X("VIB FAD", 98, "hi", "bip", 64, "dsp"), X("AMP SHP", 98, "lo", "shape", 2, "dsp"),
    X("LFO1 DEP B", 17, "hi", "bip", 64, "cf"), X("LFO1 DST B", 19, "hi", "dest", NONE, "cf"),
    X("LFO2 DST B", 22, "hi", "dest", NONE, "cf"), X("LFO2 DEP B", 24, "hi", "bip", 64, "cf"),
)
BY_NAME = {x.name: x for x in EXTRAS}
BORROWED = (70, 76, 77, 80, 82, 95, 96, 98)      # frame-side hosts, in the frame (stock reads them: NEUTRAL)
LFO3 = tuple(range(17, 25))                      # LFO3's records on a VA4 sound: 17 19 22 24 hold VA4's, DEST (20) stays 0
# what stock's DSP must see in each borrowed frame word on a VA4 voice (the feature off)
NEUTRAL = {70: 0, 76: 0, 77: 0x7F00, 80: 0, 82: 0, 95: 0, 96: 0, 98: 0}
# the VA controls whose frame word's LOW byte carries a VA4 value (the DSP masks it off the control): the 10 lists, then
# six whose fraction does not matter (tunes are whole semitones; rates). Order: DSP_SIDE's.
CARRIERS = ("WAV1", "WAV2", "SUB1", "SUB2", "SMD", "KTRK", "DST2", "AM1", "AM2", "TRG",
            "TUN1", "TUN2", "SPD1", "SPD2", "NSH", "SLI")
DSP_SIDE = tuple(x for x in EXTRAS if x.side == "dsp")
CARRIER_OF = {x.name: c for x, c in zip(DSP_SIDE, CARRIERS)}
assert len(DSP_SIDE) == len(CARRIERS) == 16

# VA4's destinations for ENVF A/B and ENV2 B (the A4's routing numbers): what the DSP can move. A VA control's name, or
# PIT / PIT1 / PIT2 (semitones) or F2FRQ F2RES F2DEP (filter 2). Others are stored, shown, and move nothing (batch 1).
DEST = {0x02: "DET1", 0x03: "DET2", 0x06: "LEV1", 0x07: "LEV2", 0x0C: "PW1", 0x0D: "PW2", 0x0E: "SPD1", 0x0F: "SPD2",
        0x10: "PWM1", 0x11: "PWM2", 0x12: "PIT1", 0x13: "PIT2", 0x14: "PIT", 0x15: "NSH", 0x17: "NLEV", 0x1B: "SNC",
        0x22: "FRQ", 0x23: "RES", 0x24: "OVR", 0x26: "DEP", 0x27: "F2FRQ", 0x28: "F2RES", 0x2B: "F2DEP", 0x64: "NCOL"}
DEST_LIST = (NONE,) + tuple(sorted(DEST))        # the page's list, in the A4's order (NONE first)
# filter 2's controls: the Multimode's records on a VA4 sound (its type the A4's 7)
F2_TYPES = ("LP2", "LP1", "BP", "HP1", "HP2", "BS", "PK")
F2_SLOTS = {"TYPE": 66, "FREQ": 67, "RESO": 68, "DEP": 69, "TRK": 79}


def carrier_word(words: dict[int, int], x: X) -> int:
    """the byte the hook carries for X, from the sound's (or SRC's) words by slot"""
    w = words[x.slot]
    return (w >> 8) & 0xFF if x.half == "hi" else w & 0xFF


def c_header() -> str:
    """wr_gen.h's VA4 lines: the frame hook's table (csrc/va4/frame.c)"""
    from ..va import machines as VM
    side = DSP_SIDE
    rows = lambda xs: ", ".join(str(x) for x in xs)   # noqa: E731
    return "\n".join([
        "/* VA4's frame-side settings (dnfw.va4.layout) */",
        f"#define VA4_TYPE {VM.TYPE}", f"#define VA4_CARRIED {len(side)}", f"#define VA4_BORROWED {len(BORROWED)}",
        f"static const unsigned char va4_host[VA4_CARRIED] = {{{rows(x.slot for x in side)}}};",
        f"static const unsigned char va4_hi[VA4_CARRIED] = {{{rows(int(x.half == 'hi') for x in side)}}};",
        f"static const unsigned char va4_carrier[VA4_CARRIED] = {{{rows(VM.SLOTS[CARRIER_OF[x.name]][1] for x in side)}}};",
        f"static const unsigned char va4_borrowed[VA4_BORROWED] = {{{rows(BORROWED)}}};",
        f"static const unsigned short va4_neutral[VA4_BORROWED] = {{{rows(NEUTRAL[s] for s in BORROWED)}}};", ""])


# ---- the panel (csrc/va4/ui.c): which stock record shows each borrowed slot, and VA4's names for it ----------------
# slot -> its record on a VA4 sound (the FLTR page's Multimode, AMP, FX, LFO3; dump_param_sets, 1.11)
RECORD = {66: 38, 70: 44, 76: 52, 77: 53, 80: 61, 82: 63, 95: 301, 96: 302, 98: 304, 17: 95, 19: 97, 22: 101, 24: 103}
KINDS = ("none", "knob", "bip", "shape", "dest", "f2type")
# record -> (short label, long name) on a VA4 track: the knob's value + FUNC + turn's hidden one (long: 18 at most)
NAMES = {38: ("F2TYP", "Filter2 Type"),
         44: ("DEP.A", "EnvF Depth A+Shape"), 52: ("DEP.B", "EnvF Depth B+Len"),
         53: ("E2SUS", "Env2 Sus+EnvF DstA"), 61: ("E2REL", "Env2 Rel+EnvF DstB"),
         63: ("E2DPB", "Env2 DepB+Shape"), 301: ("V.SPD", "Vib Speed+Env2 Len"),
         302: ("V.DEP", "Vib Depth+Env2DstB"), 304: ("V.FAD", "Vib Fade+Amp Shape"),
         95: ("1DP.B", "LFO1 Depth B"), 97: ("1DS.B", "LFO1 Dest B"), 101: ("2DS.B", "LFO2 Dest B"),
         103: ("2DP.B", "LFO2 Depth B")}


def ui_rows() -> list[tuple[int, int, str, str]]:
    """(record, slot, the knob byte's kind, the hidden byte's kind) for each record VA4 shows its own way"""
    by_slot = {}
    for x in EXTRAS:
        by_slot.setdefault(x.slot, {})[x.half] = x.kind
    rows = [(RECORD[66], 66, "f2type", "none")]
    rows += [(RECORD[s], s, k.get("hi", "none"), k.get("lo", "none")) for s, k in sorted(by_slot.items())]
    return rows


def ui_c_header() -> str:
    q = chr(34)
    rows = ui_rows()
    dn = ["NONE" if d == NONE else DEST[d] for d in DEST_LIST]
    assert all(len(n) <= 5 for n in dn + list(SHAPES) + list(F2_TYPES))
    return "\n".join([
        "/* VA4's panel (dnfw.va4.layout ui_rows) */",
        f"#define VA4_UI_N {len(rows)}",
        "enum { VA4_K_NONE, VA4_K_KNOB, VA4_K_BIP, VA4_K_SHAPE, VA4_K_DEST, VA4_K_F2TYPE };",
        f"static const unsigned short va4_ui_rid[VA4_UI_N] = {{{', '.join(str(r[0]) for r in rows)}}};",
        f"static const unsigned char va4_ui_slot[VA4_UI_N] = {{{', '.join(str(r[1]) for r in rows)}}};",
        f"static const unsigned char va4_ui_hi[VA4_UI_N] = {{{', '.join(str(KINDS.index(r[2])) for r in rows)}}};",
        f"static const unsigned char va4_ui_lo[VA4_UI_N] = {{{', '.join(str(KINDS.index(r[3])) for r in rows)}}};",
        f"#define VA4_NDEST {len(DEST_LIST)}",
        f"static const unsigned char va4_dest[VA4_NDEST] = {{{', '.join(str(d) for d in DEST_LIST)}}};",
        f"static const char va4_dest_name[VA4_NDEST][6] = {{{', '.join(q + n + q for n in dn)}}};",
        f"static const char va4_shape_name[{len(SHAPES)}][6] = {{{', '.join(q + n + q for n in SHAPES)}}};",
        f"static const char va4_f2_name[{len(F2_TYPES)}][6] = {{{', '.join(q + n + q for n in F2_TYPES)}}};", ""]) \
        + defaults_c_header()


# what MACHINE SEL and TRK + CLEAR write on a VA4 track beside the VA's 40 (rec.c fsc_write_defaults): the A4's init
# sound's VA4 settings (both bytes) and filter 2 (LP2, open, no resonance, DEP 0, TRK 0) on the Multimode's records
F2_DEFAULT = {38: 0 << 8, 36: 127 << 8, 37: 0, 49: 64 << 8, 51: 0}     # TYPE FREQ RESO ENV KEY.T


def default_words() -> dict[int, int]:
    """record -> its word on a fresh VA4 sound"""
    w: dict[int, int] = {}
    for x in EXTRAS:
        r = RECORD[x.slot]
        w[r] = w.get(r, 0) | (x.default << 8 if x.half == "hi" else x.default)
    return {**F2_DEFAULT, **w, 98: 0}          # LFO3's DEST: none (its SPD and DEP hold VA4's LFO B settings)


def defaults_c_header() -> str:
    d = default_words()
    return "\n".join([f"#define VA4_DEF_N {len(d)}",
                      f"static const unsigned short va4_def_rid[VA4_DEF_N] = {{{', '.join(str(r) for r in d)}}};",
                      f"static const unsigned short va4_def_word[VA4_DEF_N] = {{{', '.join(str(v) for v in d.values())}}};",
                      ""])
