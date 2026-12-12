"""The Monomachine effects' names on the FLTR page (docs/mfx.md).

An effect's FLTR page is Multi-Mode's page (`dnfw.mfx.coldfire`): the same records, which the
DSP side reads as that effect's controls (`dnfw.mfx2.program` R_CELLS; RING MOD `dnfw.mfx.program`).
While the active track's filter is one of them, `mfx_names` (csrc/waverider/page.c, from the UI
loop's poll, as `wr_names` does for our machines) points the records whose meaning changes at that
effect's names, so the page, the LFO and modulation destination lists and the header's parameter
line all say what the knob does; the stock pointers go back as soon as it is none of them.

v0.637 (owner, 2026-11-21: "Not sure what the filter type knob is. I don't recall a type knob
present on the MonoMachine"; the pages as the Monomachine's own): page 1 is the Monomachine's FX
page, its eight cells in its order (`dnfw.mfx2.program.R_CELLS`: A..D the envelope's ATK DEC SUS
REL, E..G Multi-Mode's FREQ RESO TYPE, H the depth, as the DSP reads them); the MnM's eighth, INP, is
H (v0.640; until then it stayed at unity, 64, and was not shown). Page 2: BASE and WDTH (the stock
band filter before the sum, open at the effect's start) and TRIG. No TYPE anywhere.

                 A    B    C    D   /  E    F    G    H
    CHORUS       DEL  DEP  SPD  MIX /  FB   WID  LP   INP
    FLANGER      DEL  DEP  SPD  MIX /  FB   WID  -    INP
    PHASER       CNTR DEP  SPD  MIX /  FB   WID  -    INP
    RING MOD     WAVE PTCH FINE MIX /  FREQ RESO -    KTRK      (v0.632's, not yet ported)
    REVERB       DEC  DAMP GATE MIX /  HP   LP   -    INP
    MNM DLY      DTIM DSND DFB  DBAS / DWID EQF  EQG  INP       (v0.644: INP; MNM FILT and F+D keep WOFS on H;
                                                               0.648-t18: EQF, EQG; page 2's A SRR)
    DYNAMIX      ATK  REL  THRS MIX  / RAT  GAIN RMS  INP       (0.648-t16: the Monomachine's order; page 2 unused)
    page 2       -    .    .    -   /  BASE WDTH -    TRIG

TRIG (page 2, H) is the filter envelope's RESET, a stock ON/OFF: ON (the start value, v0.637),
each of the track's notes restarts the effect's sweep or carrier (the reverb: chokes its old tail).
"""

from __future__ import annotations

from . import program as X

# record ids (the stock parameter table): Multi-Mode's and the filter envelope's
FREQ, RESO, TYPE, EDEL, ATK, DEC, SUS, REL, DEPTH, RSET, KEYT = 36, 37, 38, 44, 45, 46, 47, 48, 49, 50, 51
BWRT = 60
BASE_ID, WDTH_ID = 52, 53
_PAGE2 = {EDEL: ("Unused", "-"), KEYT: ("Unused", "-"), BWRT: ("Unused", "-"), RSET: ("Trig Restart", "TRIG")}
# v0.640 (owner, 2026-11-24: "The chorus doesn't have an input volume knob, so it's really quiet"): H is the
# Monomachine's own INP on CHORUS, FLANGER, PHASER and REVERB (dnfw.mfx2.program: INP^2 x 4, 64 is x1)
INP = {DEPTH: ("Input Level", "INP")}
_SWEPT = {DEC: ("Sweep Depth", "DEP"), SUS: ("Sweep Speed", "SPD"), REL: ("Dry/Wet Mix", "MIX"),
          FREQ: ("Feedback", "FB"), RESO: ("Stereo Width", "WID"), **INP}
_NO_G = {TYPE: ("Unused", "-")}
SETS = {                  # filter type -> {record id: (long name, short name)}, short <= 5
    X.CHORUS: {ATK: ("Delay Time", "DEL"), **_SWEPT, TYPE: ("Lowpass", "LP"), **_PAGE2},
    X.FLANGER: {ATK: ("Delay Time", "DEL"), **_SWEPT, **_NO_G, **_PAGE2},
    X.PHASER: {ATK: ("Sweep Center", "CNTR"), **_SWEPT, **_NO_G, **_PAGE2},
    X.RINGMOD: {ATK: ("Carrier Wave", "WAVE"), DEC: ("Carrier Pitch", "PTCH"), SUS: ("Carrier Fine", "FINE"),
                REL: ("Dry/Wet Mix", "MIX"), DEPTH: ("Key Track", "KTRK"), **_NO_G, **_PAGE2},
    X.REVERB: {ATK: ("Decay Time", "DEC"), DEC: ("Damping", "DAMP"), SUS: ("Gate Time", "GATE"),
               REL: ("Dry/Wet Mix", "MIX"), FREQ: ("Highpass", "HP"), RESO: ("Lowpass", "LP"),
               **INP, **_NO_G, **_PAGE2},
    # v0.637 (owner, 2026-11-23: the Monomachine's filter and delay "quite exactly", 1x; dnfw.mfx2.mnmchain):
    # MNM FILT, the Monomachine's FILT page; MNM DLY, its EFX page's delay. Page 2's stock band filter
    # (BASE WDTH) is hidden on both (their own BASE and WDTH are page 1's)
    X.MFILT: {ATK: ("Filter Base", "BASE"), DEC: ("Filter Width", "WDTH"), SUS: ("HP Resonance", "HPQ"),
              REL: ("LP Resonance", "LPQ"), FREQ: ("Env Attack", "ATK"), RESO: ("Env Decay", "DEC"),
              TYPE: ("Env > Base", "BOFS"), DEPTH: ("Env > Width", "WOFS"), **_PAGE2,
              RSET: ("Unused", "-"), BASE_ID: ("Unused", "-"), WDTH_ID: ("Unused", "-")},
    # v0.644 (owner, 2026-11-27: "Ensure the input knobs work on each of the Monomachine effects"): H, unused until
    # now, is INP, where the four FX machines have it (dnfw.mfx2.program._inp: (INP / 64)^2 before the delay)
    # 0.648-t18 (owner, 2026-12-11: "add EQF, EQG, and SRR for the delay parameters"; option 2: its knobs where they
    # are, EQF on F, EQG on G, SRR on page 2): the Monomachine's EQ and sample-rate reduction before the delay
    # (dnfw.mfx2.mnmeqsrr). SRR is page 2's A (EDEL: the frame word MNM F+D's DTIM is on)
    X.MDLY: {ATK: ("Delay Time", "DTIM"), DEC: ("Delay Send", "DSND"), SUS: ("Delay Feedback", "DFB"),
             REL: ("Delay Base", "DBAS"), FREQ: ("Delay Width", "DWID"), RESO: ("EQ Frequency", "EQF"),
             TYPE: ("EQ Gain", "EQG"), **INP, **_PAGE2,
             RSET: ("Unused", "-"), BASE_ID: ("Unused", "-"), WDTH_ID: ("Unused", "-"),
             EDEL: ("Sample Rate Red", "SRR")},
    # v0.638 (owner, 2026-11-24: "I would like them to be combined together"): MNM F+D, the filter then
    # the delay on one voice, in stereo. Page 1 is MNM FILT's; page 2 the delay: DTIM on the envelope's
    # delay (A), DFB on key tracking (D, 0..100: 64 the echoes stay), PING on BW.RT (G, OFF: the voice's
    # stereo image kept; ON: ping-pong). The send is whole, DBAS 0, DWID 127 (dnfw.mfx2.program)
    # v0.645 (owner, 2026-11-27: "Filter does + delay needs an input knob as well. Just to make it louder use one of
    # the free spots on page 2"): E, the stock band filter's BASE until now (hidden, held open), is INP: 0 as
    # before (x1, so every sound made before plays as it did), 127 four times (+12 dB, the others' INP's top);
    # F, its WDTH, is the delay's send, DSND: 127 as before (all sent), 0 none (the filter alone: what MNM FILT
    # was, now that MNM FILT and MNM DLY are no longer offered). The stock band filter is held open on an MNM F+D
    # voice whatever these two say (dnfw.mfx.program: its coefficients put back to open each block)
    X.MCHN: {ATK: ("Filter Base", "BASE"), DEC: ("Filter Width", "WDTH"), SUS: ("HP Resonance", "HPQ"),
             REL: ("LP Resonance", "LPQ"), FREQ: ("Env Attack", "ATK"), RESO: ("Env Decay", "DEC"),
             TYPE: ("Env > Base", "BOFS"), DEPTH: ("Env > Width", "WOFS"), **_PAGE2,
             EDEL: ("Delay Time", "DTIM"), KEYT: ("Delay Feedback", "DFB"), BWRT: ("Ping-Pong", "PING"),
             RSET: ("Unused", "-"), BASE_ID: ("Input Level", "INP"), WDTH_ID: ("Delay Send", "DSND")},
    # 0.648-t16 (owner, 2026-12-09: "FX-DYNAMIX ... (Most Important one)"): the Monomachine's DYNAMIX page, its eight in
    # its order (dnfw.mfx2.dynamix: P0..P7 = ATK REL THRS MIX RAT GAIN RMS INP). Page 2 unused: no sweep to restart
    # (TRIG), and the stock band filter is held open on its tracks as on MNM F+D's (dnfw.mfx.program, types from MCHN)
    X.DYNAMIX: {ATK: ("Attack", "ATK"), DEC: ("Release", "REL"), SUS: ("Threshold", "THRS"),
                REL: ("Dry/Wet Mix", "MIX"), FREQ: ("Ratio", "RAT"), RESO: ("Makeup Gain", "GAIN"),
                TYPE: ("RMS Time", "RMS"), **INP, **_PAGE2,
                RSET: ("Unused", "-"), BASE_ID: ("Unused", "-"), WDTH_ID: ("Unused", "-")},
}

# v0.637 (owner: "width is not at 100% by default ... Trig needs to be on ... by default"): the
# values a track's records take when MACHINE SEL puts an effect on it (rec.c mfx_filter_commit), the
# Monomachine's own start values (monomodule SpecData) but WID 127; TRIG ON; BASE 0, WDTH 127 (the
# stock band filter open). None: the record is left at the stock commit's value.
START = {
    X.CHORUS: {ATK: 64, DEC: 64, SUS: 64, REL: 127, FREQ: 0, RESO: 127, TYPE: 127},
    X.FLANGER: {ATK: 64, DEC: 64, SUS: 64, REL: 127, FREQ: 45, RESO: 127},
    X.PHASER: {ATK: 64, DEC: 64, SUS: 64, REL: 127, FREQ: 45, RESO: 127},
    X.RINGMOD: {},
    X.REVERB: {ATK: 64, DEC: 2, SUS: 127, REL: 32, FREQ: 0, RESO: 127},
    # the Monomachine's FILT start (monomodule SpecData kSharedPages): BASE 0 WDTH 127 HPQ 0 LPQ 0 ATK 0
    # DEC 32 BOFS 64 WOFS 64; its delay's: DTIM 64, DSND -32 (the stereo image kept, half sent: the
    # MnM's 64 sends nothing, and a delay machine that sends nothing is silent), DFB 28, DBAS 0, DWID 127
    X.MFILT: {ATK: 0, DEC: 127, SUS: 0, REL: 0, FREQ: 0, RESO: 32, TYPE: 64},
    # 0.648-t18: and its EQ's and SRR's (monomodule Machines.h, docs/v0636-worklog.md): EQF 64, EQG 64 (+0.9 dB at
    # the band: EQG 63 is flat), SRR 0
    X.MDLY: {ATK: 64, DEC: 32, SUS: 28, REL: 0, FREQ: 127, RESO: 64, TYPE: 64, EDEL: 0},
    # v0.638: FILT's start, then the delay's: DTIM 64 (a beat), DFB 28, PING OFF
    X.MCHN: {ATK: 0, DEC: 127, SUS: 0, REL: 0, FREQ: 0, RESO: 32, TYPE: 64, EDEL: 64, KEYT: 28, BWRT: 0},
    # 0.648-t16: DYNAMIX's own (its record in MnM OS 1.32B): ATK 64 REL 64 THRS 64 MIX 127 RAT 0 GAIN 0 RMS 0; INP 64
    # (START_ALL's H): a unity path at the start, as on the Monomachine
    X.DYNAMIX: {ATK: 64, DEC: 64, SUS: 64, REL: 127, FREQ: 0, RESO: 0, TYPE: 0},
}
SETS[X.MCHN2] = {**SETS[X.MCHN], BWRT: ("Delay Cutoff", "DCUT"), RSET: ("Delay Resonance", "DRES")}
START[X.MCHN2] = {**START[X.MCHN], BWRT: 127, RSET: 0, WDTH_ID: 64}
START_ALL = {RSET: 1, BASE_ID: 0, WDTH_ID: 127, DEPTH: 64}


def ids() -> list[int]:
    return sorted({rid for names in SETS.values() for rid in names})


def c_header(last: int = X.LAST) -> str:
    q = chr(34)
    order = ids()
    filters = sorted(t for t in SETS if t <= last)

    def row(t, col):
        return "{" + ", ".join(q + SETS[t][r][col] + q if r in SETS[t] else "0" for r in order) + "}"
    return (f"#define MFX_SETS {len(filters)}\n"
            f"static const signed char mfx_filters[MFX_SETS] = {{{', '.join(map(str, filters))}}};\n"
            f"#define MFX_NAMED {len(order)}\n"
            f"static const unsigned char mfx_named_ids[MFX_NAMED] = {{{', '.join(map(str, order))}}};\n"
            f"static const char *const mfx_named_long[MFX_SETS][MFX_NAMED] = "
            f"{{{', '.join(row(t, 0) for t in filters)}}};\n"
            f"static const char *const mfx_named_short[MFX_SETS][MFX_NAMED] = "
            f"{{{', '.join(row(t, 1) for t in filters)}}};\n"
            + start_header(last))


START_IDS = (ATK, DEC, SUS, REL, FREQ, RESO, TYPE, DEPTH, RSET, BASE_ID, WDTH_ID, EDEL, KEYT, BWRT)  # v0.638: + page 2's


def defaults(kind):
    if kind == X.MCHN2:
        return {**START_ALL, **START[kind]}
    return {**START[kind], **START_ALL}


def start_header(last: int = X.LAST) -> str:
    """mfx_start_ids[] and mfx_start[effect][k]: 0..127 (RSET 0/1), 255 left as the commit set it"""
    filters = sorted(t for t in SETS if t <= last)
    rows = []
    for t in filters:
        v = defaults(t)
        rows.append("{" + ", ".join(str(v.get(i, 255)) for i in START_IDS) + "}")
    return (f"#define MFX_START_N {len(START_IDS)}\n"
            f"static const unsigned char mfx_start_ids[MFX_START_N] = {{{', '.join(map(str, START_IDS))}}};\n"
            f"static const unsigned char mfx_start[{len(filters)}][MFX_START_N] = {{{', '.join(rows)}}};\n")
