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
    # 2026-12-24 (Eugene: VA4's FX page as the FM machines', BR OVER SRR SR.RT and OD.RT stock's; layout 2): the six
    # settings that were in FX BR, SRR and OVER's words (layout 1, below) are in LFO3's low bytes. VIB DEP and AMP SHP
    # under LFO3's MULT and WAVE, which no VA4 page shows, so no p-lock (an old pattern's LFO B lock among them) holds
    # them; the others under the LFO B settings' words (17 19 22 24), whose locks keep them as the step has them
    X("VIB SPD", 17, "lo", "knob", 32, "dsp"), X("ENV2 LEN", 22, "lo", "knob", 0, "dsp"),
    X("VIB DEP", 18, "lo", "knob", 0, "dsp"), X("ENV2 DST B", 24, "lo", "dest", NONE, "dsp"),
    X("VIB FAD", 19, "lo", "bip", 64, "dsp"), X("AMP SHP", 21, "lo", "shape", 2, "dsp"),
    X("LFO1 DEP B", 17, "hi", "bip", 64, "cf"), X("LFO1 DST B", 19, "hi", "dest", NONE, "cf"),
    X("LFO2 DST B", 22, "hi", "dest", NONE, "cf"), X("LFO2 DEP B", 24, "hi", "bip", 64, "cf"),
    X("FORK", 2, "lo", "fork", 0, "cf"),         # t44: the tuning fork (FORK_* below), under LFO1's MULT
)
BY_NAME = {x.name: x for x in EXTRAS}
BORROWED = (70, 76, 77, 80, 82)                  # frame-side hosts, in the frame (stock reads them: NEUTRAL)
LFO3 = tuple(range(17, 25))                      # LFO3's records on a VA4 sound: VA4's (both bytes), DEST (20) stays 0
# what stock's DSP must see in each borrowed frame word on a VA4 voice (the feature off)
NEUTRAL = {70: 0, 76: 0, 77: 0x7F00, 80: 0, 82: 0}
# ---- layout 2 (2026-12-24): the marker, and layout 1's sounds -------------------------------------------------------
# A VA4 sound is layout 2 when LFO3 MODE's low byte (slot 23: stock reads MODE by its high byte only, 0x40137726; no VA4
# page shows it, so no p-lock holds it) is MARK. Layout 1 (2026-12-20..12-23; every sound saved by t15 and before, the
# approved 001-013 among them) kept the six in FX BR, SRR and OVER (OLD). frame.c reads a layout-1 voice from there, its
# BR, SRR and OVER neutral (0) as before; the UI loop (pages.c va4_relayout) moves a layout-1 sound in the kit to
# layout 2 when it sees it: the six bytes to their places, BR SRR OVER at stock's defaults, then the marker
MARK_SLOT, MARK = 23, 0x5A
OLD = {"VIB SPD": (95, "hi"), "ENV2 LEN": (95, "lo"), "VIB DEP": (96, "hi"), "ENV2 DST B": (96, "lo"),
       "VIB FAD": (98, "hi"), "AMP SHP": (98, "lo")}
OLD_BORROWED = (95, 96, 98)                      # layout 1's hosts: neutral (0) on a layout-1 voice
OLD_RECORDS = {95: 301, 96: 302, 98: 304}        # their records (FX BR, SRR, OVER)
assert all(BY_NAME[n].half == "lo" and BY_NAME[n].slot in LFO3 for n in OLD)
assert MARK_SLOT in LFO3 and all(x.slot != MARK_SLOT for x in EXTRAS)
# 2026-12-21: VA4's AMP envelope is ours (the DSP program, the A4's law and shapes). On a VA4 voice the hook leaves stock's
# amp open (digikit-next findings/115: an index is trunc(127 x word / 32512), SUS min(word / 32512, 1); index 127 never
# falls; mode 0x0100 ADSR; reset 0 keeps the gain at a retrigger): ATK's high byte 0, DEC SUS REL's 0x7F, and the real
# value (OUT's high byte: p-locks and LFOs in it) in that word's LOW byte, where stock's index rule can't see it
# (0x00FF -> 0, 0x7FFF -> 127, SUS held to 1). t44: the low byte is OUT >> 7 (half steps, 0..254); the DSP reads AMP_CARRY[name]'s
# low byte / 2. Full 16-bit: not taken (whether stock's unpack reads 0x8000.. as unsigned is unchecked). MODE and RSET: AMP_FIXED
AMP_CARRY = {"ATK": 81, "DEC": 83, "SUS": 84, "REL": 85}
# t48 (Eugene: pops at a voice's start in 2-voice poly): ATK's high byte 8, not 0. Stock's gain sits at full once a note
# has opened it (reset 0 keeps it at a retrigger), so this acts only where stock's gain starts from 0 (a slot's first
# note; after stock fades a voice out, as at a steal): a 90-sample (1.9 ms) rise instead of a 1-sample step (table A
# read in the SHARC runner, out/va4/pops/atable.py: index 8 = 1/0.0111 samples; 10 = 149, as findings/115 measured)
AMP_OPEN = {81: 0x08, 83: 0x7F, 84: 0x7F, 85: 0x7F}            # the high byte stock sees
AMP_FIXED = {91: 0x0100, 92: 0}                                 # MODE ADSR, RSET off
AMP_FLOOR = 2.0 ** -16                                          # our AMP falling under it is 0 (-96 dB: PERC's quiet level)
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


# ---- the A4's tuning-fork LFO (t44, 2026-12-21; Eugene: "LFO speed tied to note pitch - build it now") ------------
# The A4's LFO MUL has 36 places: x1..x2k (tempo), .1...2k (120 BPM), and the tuning fork x1..x2k, which "syncs the LFO
# to OSC1" (LFO1) / OSC2 (LFO2) [manual App. A]. Its rate: the oscillator's frequency x SPD x MUL / 32768 (SPD 32 at
# fork x1k is 1:1 with the note, x2k at SPD 32 an octave up) [community: elektronauts, consistent with the 1:1 point;
# not on an A4 here]. One a voice (the DSP runs one): FORK, the LOW byte of LFO1's MULT word (stock reads MULT, DEST,
# WAVE and MODE by their high byte only: 0x40137726, mvsb; its save, load and copies keep the low byte): 0 off, 1..12
# LFO1 a fork x1..x2k (on OSC1), 13..24 LFO2 (on OSC2). That LFO's own MULT then does nothing; its SPD WAV SPH MODE FADE
# DEST DEP and its B route are the fork's.
FORK_NAMES = ("OFF",) + tuple(f"{j}x{m}" for j in (1, 2) for m in ("1", "2", "4", "8", "16", "32", "64", "128", "256",
                                                                     "512", "1K", "2K"))
FORK_SLOT = 2                                    # LFO1's MULT (record 76, dump_param_sets 1.11)
assert len(FORK_NAMES) == 25 and all(len(n) <= 5 for n in FORK_NAMES)
LFO_FIELD = {"SPD": 1, "MULT": 2, "FADE": 3, "DEST": 4, "WAVE": 5, "SPH": 6, "MODE": 7, "DEP": 8}   # slot 8 j + f
# To the DSP each block (frame.c, a VA4 voice whose LFO1, else LFO2, is a fork; all 0 otherwise): 56 bits in seven
# bytes of frame words stock does not use on a VA4 voice: AMP HOLD (82, whole: ADSR never reads HOLD, digikit findings/115;
# the setter clamps its index), and the LOW bytes of FLTR's TYPE (66), DEL (70), RSET (75), KEY.T (79: our DSP masks it)
# and AMP MODE (91: the unpack reads MODE by value >> 8, findings/115). 66, 70, 75, 79 are the stock filter's and its
# envelope's, and that filter is off on a VA4 track (program.stock_filter_off); their high bytes are kept.
FORK_BYTES = ((82, 8), (82, 0), (66, 0), (70, 0), (75, 0), (79, 0), (91, 0))     # (slot, shift of the byte in it)
# field -> its parts (byte, bit, width), least significant part first. M: 0 off, 1..12 x1..x2k; J the LFO (0 LFO1 on
# OSC1, 1 LFO2 on OSC2); SPD SPH FAD DA DB as stored (bip 64 = 0 where it is one); WAV 0..6; MODE 0..4; IA / IB the
# DSP's routes table index (program.MODS) of DST A / DST B, FORK_NONE for none
FORK_FIELDS = {"M": ((0, 4, 4),), "J": ((0, 3, 1),), "WAV": ((0, 0, 3),), "SPD": ((1, 0, 7),), "SPH": ((2, 0, 7),),
               "FAD": ((3, 0, 7),), "DA": ((4, 0, 7),), "DB": ((5, 0, 7),), "IA": ((6, 0, 5),), "MODE": ((6, 5, 3),),
               "IB": ((1, 7, 1), (2, 7, 1), (3, 7, 1), (4, 7, 1), (5, 7, 1))}
FORK_NONE = 31
assert sum(w for parts in FORK_FIELDS.values() for _b, _s, w in parts) == 56


def fork_pack(f: dict[str, int]) -> tuple[int, ...]:
    """the seven bytes for the fields F (FORK_FIELDS' names)"""
    out = [0] * 7
    for name, parts in FORK_FIELDS.items():
        v, at = f.get(name, 0), 0
        for b, s, w in parts:
            out[b] |= ((v >> at) & ((1 << w) - 1)) << s
            at += w
    return tuple(out)


def fork_unpack(bs) -> dict[str, int]:
    out = {}
    for name, parts in FORK_FIELDS.items():
        v = at = 0
        for b, s, w in parts:
            v |= ((bs[b] >> s) & ((1 << w) - 1)) << at
            at += w
        out[name] = v
    return out


def fork_tables() -> tuple[tuple[int, ...], tuple[int, ...]]:
    """(stock DEST slot -> routes index, A4 routing number -> routes index), FORK_NONE where none. DST A is the LFO's own
    DEST (a slot: OSC1's TUN / FIN reach PIT1, OSC2's PIT2); DST B an A4 number (DEST)"""
    from ..va import machines as VM
    from ..va import program as P
    by_slot = {VM.SLOTS[c][1]: c for c in P.MODS if c in VM.SLOTS}
    by_slot.update({VM.SLOTS["TUN1"][1]: "PIT1", VM.SLOTS["FIN1"][1]: "PIT1", VM.SLOTS["TUN2"][1]: "PIT2",
                    VM.SLOTS["FIN2"][1]: "PIT2", F2_SLOTS["FREQ"]: "F2FRQ", F2_SLOTS["RESO"]: "F2RES",
                    F2_SLOTS["DEP"]: "F2DEP"})
    a = tuple(P.MOD_OF[by_slot[s]] if s in by_slot else FORK_NONE for s in range(128))
    b = tuple(P.MOD_OF[DEST[n]] if n in DEST else FORK_NONE for n in range(128))
    return a, b


def fork_c_header() -> str:
    a, b = fork_tables()
    rows = lambda xs: ", ".join(str(x) for x in xs)   # noqa: E731
    by = {k: v for k, v in FORK_FIELDS.items()}
    lines = ["/* the tuning-fork LFO (dnfw.va4.layout FORK_*) */",
             f"#define VA4_FORK_SLOT {FORK_SLOT}",
             f"static const char va4_fork_name[{len(FORK_NAMES)}][6] = {{{', '.join(chr(34) + n + chr(34) for n in FORK_NAMES)}}};",
             f"static const unsigned char va4_fork_ia[128] = {{{rows(a)}}};",
             f"static const unsigned char va4_fork_ib[128] = {{{rows(b)}}};",
             f"static const unsigned char va4_fork_wslot[7] = {{{rows(s for s, _ in FORK_BYTES)}}};",
             f"static const unsigned char va4_fork_wshift[7] = {{{rows(sh for _, sh in FORK_BYTES)}}};",
             f"#define VA4_FORK_NONE {FORK_NONE}"]
    names = ("M", "J", "WAV", "SPD", "SPH", "FAD", "DA", "DB", "IA", "MODE", "IB")
    assert set(names) == set(by)
    lines.append("enum { " + ", ".join(f"VA4_FK_{n}" for n in names) + ", VA4_FK_N };")
    flat = [(names.index(n), b_, s_, w_) for n in names for b_, s_, w_ in by[n]]
    lines.append(f"#define VA4_FK_PARTS {len(flat)}")
    lines.append("static const unsigned char va4_fk_part[VA4_FK_PARTS][4] = {" +
                 ", ".join(f"{{{f}, {b_}, {s_}, {w_}}}" for f, b_, s_, w_ in flat) + "};")
    return "\n".join(lines) + "\n"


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
        f"static const unsigned short va4_neutral[VA4_BORROWED] = {{{rows(NEUTRAL[s] for s in BORROWED)}}};",
        "/* layout 2 (2026-12-24): its marker; layout 1's hosts (a voice without the marker), its BR SRR OVER neutral */",
        f"#define VA4_MARK_SLOT {MARK_SLOT}", f"#define VA4_MARK {MARK}", f"#define VA4_MARK_RID {RECORD[MARK_SLOT]}",
        f"static const unsigned char va4_host1[VA4_CARRIED] = {{{rows(OLD.get(x.name, (x.slot, x.half))[0] for x in side)}}};",
        f"static const unsigned char va4_hi1[VA4_CARRIED] = {{{rows(int(OLD.get(x.name, (x.slot, x.half))[1] == 'hi') for x in side)}}};",
        f"#define VA4_OLD_N {len(OLD_BORROWED)}",
        f"static const unsigned char va4_old_slot[VA4_OLD_N] = {{{rows(OLD_BORROWED)}}};",
        f"static const unsigned short va4_old_rid[VA4_OLD_N] = {{{rows(OLD_RECORDS[s] for s in OLD_BORROWED)}}};",
        "/* the move to layout 2 (pages.c va4_relayout): each of the six, its slot now (its low byte), and layout 1's */",
        f"#define VA4_MOVED {len(OLD)}",
        f"static const unsigned char va4_mv_slot[VA4_MOVED] = {{{rows(BY_NAME[n].slot for n in OLD)}}};",
        f"static const unsigned short va4_mv_rid[VA4_MOVED] = {{{rows(RECORD[BY_NAME[n].slot] for n in OLD)}}};",
        f"static const unsigned char va4_mv_from[VA4_MOVED] = {{{rows(OLD[n][0] for n in OLD)}}};",
        f"static const unsigned char va4_mv_hi[VA4_MOVED] = {{{rows(int(OLD[n][1] == 'hi') for n in OLD)}}};",
        f"#define VA4_AMP_N {len(AMP_OPEN)}",
        f"static const unsigned char va4_amp_slot[VA4_AMP_N] = {{{rows(AMP_OPEN)}}};",
        f"static const unsigned char va4_amp_open[VA4_AMP_N] = {{{rows(AMP_OPEN.values())}}};",
        f"#define VA4_FIXED_N {len(AMP_FIXED)}",
        f"static const unsigned char va4_fixed_slot[VA4_FIXED_N] = {{{rows(AMP_FIXED)}}};",
        f"static const unsigned short va4_fixed_word[VA4_FIXED_N] = {{{rows(AMP_FIXED.values())}}};", ""]) \
        + fork_c_header()


# ---- the panel (csrc/va4/ui.c): which stock record shows each borrowed slot, and VA4's names for it ----------------
# slot -> its record on a VA4 sound (the FLTR page's Multimode, AMP, FX, LFO3; dump_param_sets, 1.11)
RECORD = {66: 38, 70: 44, 76: 52, 77: 53, 80: 61, 82: 63, 17: 95, 18: 96, 19: 97, 21: 99, 22: 101, 23: 102, 24: 103,
          2: 76}
# "stock": the knob keeps stock's own display; "mark": layout 2's marker (kept as a hidden byte is)
KINDS = ("none", "knob", "bip", "shape", "dest", "f2type", "fork", "stock", "mark")
# record -> (short label, long name) on a VA4 track: the knob's value (its word's high byte; the hidden low byte has
# its own knob on VA4's pages, PAGES below). Long: 18 at most
NAMES = {38: ("F2TYP", "Filter2 Type"),
         44: ("DEP.A", "EnvF Depth A"), 52: ("DEP.B", "EnvF Depth B"),
         53: ("E2SUS", "Env2 Sustain"), 61: ("E2REL", "Env2 Release"),
         63: ("E2DPB", "Env2 Depth B"),
         95: ("1DP.B", "LFO1 Depth B"), 97: ("1DS.B", "LFO1 Dest B"), 101: ("2DS.B", "LFO2 Dest B"),
         103: ("2DP.B", "LFO2 Depth B")}     # (76, LFO1's MULT: stock's own name; its low byte is FORK)


def ui_rows() -> list[tuple[int, int, str, str]]:
    """(record, slot, the knob byte's kind, the hidden byte's kind) for each record VA4 shows its own way"""
    by_slot = {}
    for x in EXTRAS:
        by_slot.setdefault(x.slot, {})[x.half] = x.kind
    by_slot[MARK_SLOT] = {"lo": "mark"}
    rows = [(RECORD[66], 66, "f2type", "none")]
    rows += [(RECORD[s], s, k.get("hi", "stock"), k.get("lo", "none")) for s, k in sorted(by_slot.items())]
    return rows


def ui_c_header() -> str:
    q = chr(34)
    rows = ui_rows()
    dn = ["NONE" if d == NONE else DEST[d] for d in DEST_LIST]
    assert all(len(n) <= 5 for n in dn + list(SHAPES) + list(F2_TYPES))
    return "\n".join([
        "/* VA4's panel (dnfw.va4.layout ui_rows) */",
        f"#define VA4_UI_N {len(rows)}",
        "enum { VA4_K_NONE, VA4_K_KNOB, VA4_K_BIP, VA4_K_SHAPE, VA4_K_DEST, VA4_K_F2TYPE, VA4_K_FORK, VA4_K_STOCK, "
        "VA4_K_MARK };",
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
        if x.kind == "fork":                     # (LFO1's MULT: the VA's own default; its low byte 0 there)
            continue
        r = RECORD[x.slot]
        w[r] = w.get(r, 0) | (x.default << 8 if x.half == "hi" else x.default)
    w[RECORD[MARK_SLOT]] = w.get(RECORD[MARK_SLOT], 0) | MARK     # layout 2's marker
    return {**F2_DEFAULT, **w, 98: 0}          # LFO3's DEST: none (its records hold VA4's settings)


def defaults_c_header() -> str:
    d = default_words()
    return "\n".join([f"#define VA4_DEF_N {len(d)}",
                      f"static const unsigned short va4_def_rid[VA4_DEF_N] = {{{', '.join(str(r) for r in d)}}};",
                      f"static const unsigned short va4_def_word[VA4_DEF_N] = {{{', '.join(str(v) for v in d.values())}}};",
                      ""])


# ---- VA4's own pages on the FLTR, AMP and LFO keys (csrc/va4/pages.c; owner's design 2026-12-20) ----------------
# Every A4 setting on a knob of its own, named: the same job on the same knob on similar pages, every page titled. The
# keys' page lists are swapped while the active track is VA4 (stock's otherwise); a page id above stock's 36 is ours
# (0x400c2474, the id -> descriptor accessor, answers for them). SYN keeps the VA's first SYN_PAGES pages (t46: OSC1,
# OSC2, NOISE/PWS, OSC1+2): its FILTER and ENV2 controls moved here. FX is stock's (2026-12-24: its page too).
SYN_PAGES = 4
PAGE_FIRST = 37
PAGE_TAG = 10                                   # the ninth column (the track level), as every stock sound page's
# a cell: (label, what): ("va", VA control) one of the VA's 40, drawn as the VA draws it; ("x", EXTRAS name) a VA4
# setting (its half of its host's word); ("rec", record, kind) a stock record on a VA4 sound (filter 2, the FLTR
# envelope's ATK..REL)
_F = ("FLTR", "AMP", "LFO")
PAGES = (
    (37, "FLTR", "FILTERS", "VA4 Filters", (
        # t45 (Eugene 2026-12-21): the envelope depths beside the cutoffs; the keytracks (set once) on ENV F
        ("F1FRQ", ("va", "FRQ")), ("F1RES", ("va", "RES")), ("F1DEP", ("va", "DEP")), ("OVR", ("va", "OVR")),
        ("F2FRQ", ("rec", 36, "knob")), ("F2RES", ("rec", 37, "knob")), ("F2DEP", ("rec", 49, "bip")),
        ("F2TYP", ("rec", 38, "f2type")))),
    (38, "FLTR", "ENV F", "VA4 Filter Env", (
        ("ATK", ("rec", 45, "knob")), ("DEC", ("rec", 46, "knob")), ("SUS", ("rec", 47, "knob")),
        ("REL", ("rec", 48, "knob")), ("SHP", ("x", "ENVF SHP")), ("LEN", ("x", "ENVF LEN")),
        ("F1TRK", ("va", "FTRK")), ("F2TRK", ("rec", 51, "knob")))),
    (39, "FLTR", "ENVF ROUTE", "VA4 EnvF Route", (
        ("DST A", ("x", "ENVF DST A")), ("DEP A", ("x", "ENVF DEP A")), ("DST B", ("x", "ENVF DST B")),
        ("DEP B", ("x", "ENVF DEP B")), None, None, None, None)),
    (40, "AMP", "ENV 2", "VA4 Env 2", (
        ("ATK", ("va", "ATK2")), ("DEC", ("va", "DEC2")), ("SUS", ("x", "ENV2 SUS")), ("REL", ("x", "ENV2 REL")),
        ("SHP", ("x", "ENV2 SHP")), ("LEN", ("x", "ENV2 LEN")), None, None)),
    (41, "AMP", "ENV2 ROUTE", "VA4 Env2 Route", (
        ("DST A", ("va", "DST2")), ("DEP A", ("va", "DEP2")), ("DST B", ("x", "ENV2 DST B")),
        ("DEP B", ("x", "ENV2 DEP B")), None, None, None, None)),
    (42, "LFO", "LFO ROUTE", "VA4 LFO Route", (
        ("1DSTB", ("x", "LFO1 DST B")), ("1DEPB", ("x", "LFO1 DEP B")), ("2DSTB", ("x", "LFO2 DST B")),
        ("2DEPB", ("x", "LFO2 DEP B")), ("V.SPD", ("x", "VIB SPD")), ("V.DEP", ("x", "VIB DEP")),
        ("V.FAD", ("x", "VIB FAD")), ("FORK", ("x", "FORK")))),
    # 2026-12-21 (owner-approved: every control named, no stock knob whose storage VA4 borrows): AMP's first page is
    # VA4's own: the amp envelope (stock's ATK DEC SUS REL records) and its A4 shape, PAN, VOL; stock's HOLD (ENV2 DEP
    # B's host), MODE and RSET are gone. 2026-12-24 (Eugene: "replicate how FX works on the FM machines"): FX is stock's
    # page 16 again (BR OVER SRR SR.RT DEL REV CHR OD.RT LEV), VA4's page 44 (the sends alone) gone: the six that were
    # in BR, SRR and OVER's words are in LFO3's low bytes (EXTRAS, layout 2)
    (43, "AMP", "AMP", "VA4 Amp", (
        ("ATK", ("rec", 62, "knob")), ("DEC", ("rec", 64, "knob")), ("SUS", ("rec", 65, "knob")),
        ("REL", ("rec", 66, "knob")), ("SHP", ("x", "AMP SHP")), None, ("PAN", ("rec", 71, "bip")),
        ("VOL", ("rec", 72, "knob")))),
)
# each key's pages on a VA4 track (stock ids where a stock page stays: AMP's 14, LFO1 4, LFO2 5)
KEY_PAGES = {"FLTR": (37, 38, 39), "AMP": (43, 40, 41), "LFO": (4, 5, 42)}       # (FX: stock's, 16)
# the keys' views: their place in the main view (*0x44647980) and their class (vtable), 1.11
KEY_VIEWS = {"FLTR": (0x114, 0x401E20B4), "AMP": (0x11C, 0x401E1F10), "LFO": (0x12C, 0x40205614)}
KEY_STOCK = {"FLTR": (12, 13), "AMP": (14,), "LFO": (4, 5, 6)}
HOSTS = tuple(sorted({x.slot for x in EXTRAS if any(y.slot == x.slot and y.half == "lo" for y in EXTRAS)}))
CELL_KINDS = ("none", "knob", "bip", "shape", "dest", "f2type", "fork", "va")   # (1..6 are ui.c's VA4_K_*)


def cell_of(what) -> tuple[int, int, int, str, int]:
    """-> (record, slot, half (0 the knob's byte, 1 the hidden one), kind, VA control index or -1)"""
    from ..va import machines as VM
    if what[0] == "va":
        r, s, _lo, _t = VM.SLOTS[what[1]]
        return r, s, 0, "va", VM.CONTROLS.index(what[1])
    if what[0] == "x":
        x = BY_NAME[what[1]]
        return RECORD[x.slot], x.slot, int(x.half == "lo"), x.kind, -1
    return what[1], {36: 67, 37: 68, 38: 66, 51: 79, 45: 71, 46: 72, 47: 73, 48: 74, 49: 69,
                     62: 81, 64: 83, 65: 84, 66: 85, 71: 89, 72: 90, 67: 88, 68: 86, 69: 87}[what[1]], 0, what[2], -1


# t45 (Eugene: SHP and LEN don't show the box at the top): a hidden byte's knob never reaches stock's knob path, so
# stock's name-and-value overlay never shows for it; t46: pages.c sets stock's own title overlay ("NAME=VALUE", as
# stock's knobs) with these names (<= 19 chars); a word's high byte turned there (a trig held) uses its record's name
TIPS = {"ENVF SHP": "EnvF Shape", "ENVF LEN": "EnvF Gate Length", "ENVF DST A": "EnvF Destination A",
        "ENVF DST B": "EnvF Destination B", "ENV2 SHP": "Env2 Shape", "ENV2 LEN": "Env2 Gate Length",
        "ENV2 DST B": "Env2 Destination B", "AMP SHP": "Amp Shape", "FORK": "LFO Tuning Fork",
        "VIB SPD": "Vibrato Speed", "VIB DEP": "Vibrato Depth", "VIB FAD": "Vibrato Fade"}   # (2026-12-24: hidden now)


def pages_c_header() -> str:
    """wr_gen.h's VA4 page lines (csrc/va4/pages.c)"""
    q = chr(34)
    n = len(PAGES)
    assert [p[0] for p in PAGES] == list(range(PAGE_FIRST, PAGE_FIRST + n))
    rid, slot, half, kind, vaj, host, labels, tips = [], [], [], [], [], [], [], []
    for _id, _key, title, sub, cells in PAGES:
        assert len(cells) == 8 and len(title) <= 15 and len(sub) <= 15
        for c in cells:
            if c is None:
                rid.append(0); slot.append(0); half.append(0); kind.append(0); vaj.append(-1); host.append(0)
                labels.append(""); tips.append("")
                continue
            lab, what = c
            assert len(lab) <= 5
            r, s, h, k, j = cell_of(what)
            rid.append(r); slot.append(s); half.append(h); kind.append(CELL_KINDS.index(k)); vaj.append(j)
            host.append(int(s in HOSTS)); labels.append(lab)
            tips.append(TIPS[what[1]] if h else "")
            assert len(tips[-1]) <= 19 and (not h or tips[-1])
    rows = lambda xs: ", ".join(str(int(x)) for x in xs)   # noqa: E731
    lists = []
    for k in _F:
        ids, st = KEY_PAGES[k], KEY_STOCK[k]
        at, vt = KEY_VIEWS[k]
        lists.append(f"{{{at:#x}, {vt:#x}u, {len(ids)}, {{{rows(ids + (0,) * (4 - len(ids)))}}}, "
                     f"{len(st)}, {{{rows(st + (0,) * (4 - len(st)))}}}}}")
    descs = []
    for i, (_id, _key, _t, _s, cells) in enumerate(PAGES):
        recs = [0 if c is None or cell_of(c[1])[2] else cell_of(c[1])[0] for c in cells] + [PAGE_TAG]
        descs.append(f"{{va4_pg_str[{2 * i}].s, va4_pg_str[{2 * i + 1}].s, {{{rows(recs)}}}}}")
    titles = []
    for _id, _key, title, sub, _c in PAGES:
        titles.append(f"{{{len(title)}, {len(title)}, -1, {q}{title}{q}}}")
        titles.append(f"{{{len(sub)}, {len(sub)}, -1, {q}{sub}{q}}}")
    return "\n".join([
        "/* VA4's pages on FLTR, AMP and LFO (dnfw.va4.layout PAGES) */",
        f"#define VA4_SYN_PAGES {SYN_PAGES}", f"#define VA4_PG_FIRST {PAGE_FIRST}", f"#define VA4_PG_N {n}",
        "enum { VA4_C_NONE, VA4_C_KNOB, VA4_C_BIP, VA4_C_SHAPE, VA4_C_DEST, VA4_C_F2TYPE, VA4_C_FORK, VA4_C_VA };",
        "#ifdef VA4_PAGES_TABLES                 /* (csrc/va4/pages.c's only) */",
        f"static const unsigned short va4_pg_rid[VA4_PG_N * 8] = {{{rows(rid)}}};",
        f"static const unsigned char va4_pg_slot[VA4_PG_N * 8] = {{{rows(slot)}}};",
        f"static const unsigned char va4_pg_lo[VA4_PG_N * 8] = {{{rows(half)}}};",
        f"static const unsigned char va4_pg_kind[VA4_PG_N * 8] = {{{rows(kind)}}};",
        f"static const signed char va4_pg_va[VA4_PG_N * 8] = {{{rows(vaj)}}};",
        f"static const unsigned char va4_pg_host[VA4_PG_N * 8] = {{{rows(host)}}};",
        f"static const char va4_pg_label[VA4_PG_N * 8][6] = {{{', '.join(q + x + q for x in labels)}}};",
        f"static const char va4_pg_tip[VA4_PG_N * 8][20] = {{{', '.join(q + x + q for x in tips)}}};",
        "/* the keys' views (their place in the main view, their class) and page lists, ours and stock's */",
        "typedef struct { unsigned short at; unsigned int vt; int n; int ids[4]; int sn; int sids[4]; } va4_list_t;",
        f"#define VA4_KEYS {len(_F)}",
        f"static const va4_list_t va4_key_pages[VA4_KEYS] = {{{', '.join(lists)}}};",
        "/* the descriptors' title and subtitle: std::string's characters, after their (length, capacity, -1) */",
        "typedef struct { int len, cap, ref; char s[16]; } va4_str_t;",
        f"static const va4_str_t va4_pg_str[VA4_PG_N * 2] = {{{', '.join(titles)}}};",
        "/* the page descriptors stock reads (0x400c2474's, 44 bytes): title, subtitle, 8 records (a hidden half's 0:",
        " * stock never turns it) and the tag */",
        "typedef struct { const char *title, *sub; unsigned int rec[9]; } va4_desc_t;",
        f"static const va4_desc_t va4_desc[VA4_PG_N] = {{{', '.join(descs)}}};",
        "#endif", ""]) + lfob_c_header()


# ---- LFO1 and LFO2's B routes (csrc/va4/lfob.c; 2026-12-21) ------------------------------------------------------
# On a VA4 voice, once a block after stock's LFOs (the frame hook), LFO j also moves its B destination by DEP B, with
# the A route's own output (waveform, phase, fade: the LFO's state), scaled as stock scales its DEP: DEP B 127 moves as
# DEP 127 does. DST B is an A4 routing number: LFO_B_SLOT gives the slot a DN2 LFO reaches for it (dnfw.va4.a4
# LFO_DST, the converter's A-route map, as the slot presets._dest gives), 0 where none: an LFO's own settings (L1..:
# stock's LFOs have run by then), the borrowed settings (frame.c writes them neutral after) and LFO3's.
LFO_B = (("LFO1 DST B", "LFO1 DEP B"), ("LFO2 DST B", "LFO2 DEP B"))


def lfo_b_slot() -> tuple[int, ...]:
    """A4 routing number (0..127) -> the OUT slot LFO B moves, 0 none"""
    from . import a4 as A4
    from ..va import presets as P
    out = []
    for d in range(128):
        n = A4.LFO_DST.get(d)
        s = 0 if n is None or n.startswith("L1") else P._dest(n)
        out.append(0 if s in BORROWED or s in LFO3 or s <= 16 or s > 100 else s)
    return tuple(out)


def lfob_c_header() -> str:
    q = lambda n: BY_NAME[n].slot          # noqa: E731
    assert all(BY_NAME[a].half == BY_NAME[b].half == "hi" for a, b in LFO_B)
    return "\n".join([
        "/* LFO1 and LFO2's B routes (dnfw.va4.layout LFO_B, lfo_b_slot) */",
        f"static const unsigned char va4_lfob_dst[2] = {{{q(LFO_B[0][0])}, {q(LFO_B[1][0])}}};",
        f"static const unsigned char va4_lfob_dep[2] = {{{q(LFO_B[0][1])}, {q(LFO_B[1][1])}}};",
        f"static const unsigned char va4_lfob_slot[128] = {{{', '.join(str(s) for s in lfo_b_slot())}}};", ""])
