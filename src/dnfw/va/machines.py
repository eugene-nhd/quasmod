"""The VA synth on the ColdFire: its machine type, its names, and where its 40 controls sit. The one
table the ColdFire's generated C header (dnfw.waverider.pages) and the DSP program will read. No
numpy: the build imports this (also in the browser patcher).

After De-Pattern's FASCIA and ORGAN (dnfw.fascia.machines, dnfw.organ.machines; AGPL-3.0): every
control rides a stock parameter record, so it is p-lockable, slid, saved with the sound and copied as
any stock control. The VA is the first to use **all 40** records a WaveTone-like sound can have:
WaveTone's 25 (slots 25..49) and FM Tone's 15 on slots 50..64.

The panel (pages, names, ranges, defaults) is the prototype's, `synth-model/src/vasynth/params.py`,
held equal by test/test_va_coldfire.py where that folder is present. Where each control went:

- 13 controls need few steps and take the 13 records whose range is short: the two tunes on
  WaveTone's TUN1 / TUN2 (4..124, held to -24..+24 here), the lists and switches on the others;
- 27 need 128 steps and take the 27 records that have them (word >> 8 is the knob);
- ten of those 27 have a stock MIDI CC on this track: the levels, FRQ, RES, OVR, DEP, DEC, PW, PW;
- FM Tone's 235..237 have no modulation mask (no LFO destination): BND, SLI and the filter's TRK;
- FM Tone's 208..211 run to 0x7ffe (fine steps): the fine tunes and the detunes.

A saved sound keeps each value by its record's slot, so SLOTS must not change after a release. The
order on the pages may (PAGES).
"""

from __future__ import annotations

TYPE = 18                                 # FM+ Stat's, freed on ep/va (docs: notes/VA-ON-T18.md)
KIND = TYPE - 4                           # is_wr's answer (dnfw.waverider.pages)
LONG, SHORT = "VA", "VA"                  # MACHINE SEL's names
LISTED = True

WAV1 = ("SAW", "TPUL", "PULS", "TRI", "FDB", "OFF")
WAV2 = ("SAW", "TPUL", "PULS", "TRI", "OFF")
SUB = ("OFF", "1OCT", "2OCT", "2PUL", "5TH")
SMD = ("OFF", "2>1", "1>2", "METAL")
SHP = ("LIN", "EXPD", "EXPA", "EXP", "FULL", "FULLE")
ONOFF = ("OFF", "ON")

# page -> its eight controls, knobs A..H
PAGES = {
    "OSC1": ("TUN1", "FIN1", "DET1", "LEV1", "WAV1", "SUB1", "PW1", "PWM1"),
    "NOISE": ("NSH", "NCOL", "NFAD", "NLEV", "SPD1", "SPD2", "TRK1", "TRK2"),
    "OSC2": ("TUN2", "FIN2", "DET2", "LEV2", "WAV2", "SUB2", "PW2", "PWM2"),
    "OSC1+2": ("AM1", "SMD", "SNC", "BND", "AM2", "TRG", "SLI", "DRFT"),
    "FILTER": ("FRQ", "RES", "OVR", "FTRK", "DEP", "ATK", "DEC", "SHP"),
}
CONTROLS = tuple(c for page in PAGES.values() for c in page)          # page order, 40
PAGE_TITLES = tuple(PAGES)
PAGE_SUBTITLES = tuple(f"{LONG} {t.capitalize()}" for t in PAGES)

CHOICES = {"WAV1": WAV1, "WAV2": WAV2, "SUB1": SUB, "SUB2": SUB, "SMD": SMD, "SHP": SHP,
           "TRK1": ONOFF, "TRK2": ONOFF, "AM1": ONOFF, "AM2": ONOFF, "TRG": ONOFF}
TUNES = ("TUN1", "TUN2")                  # semitones; FUNC + turn: an octave
BIPOLAR = (*TUNES, "FIN1", "FIN2", "PW1", "PW2", "NCOL", "NFAD", "BND", "OVR", "FTRK", "DEP")   # 0 at 64
# the starting sound (MACHINE SEL, TRK + CLEAR), in the panel's units: a plain saw, the filter open
DEFAULTS = {
    "TUN1": 0, "FIN1": 0, "DET1": 0, "LEV1": 100, "WAV1": 0, "SUB1": 0, "PW1": 0, "PWM1": 0,
    "NSH": 127, "NCOL": 0, "NFAD": 0, "NLEV": 0, "SPD1": 40, "SPD2": 46, "TRK1": 1, "TRK2": 1,
    "TUN2": 0, "FIN2": 0, "DET2": 0, "LEV2": 0, "WAV2": 0, "SUB2": 0, "PW2": 0, "PWM2": 0,
    "AM1": 0, "SMD": 0, "SNC": 127, "BND": 0, "AM2": 0, "TRG": 0, "SLI": 0, "DRFT": 24,
    "FRQ": 127, "RES": 25, "OVR": 0, "FTRK": 0, "DEP": 0, "ATK": 0, "DEC": 64, "SHP": 1,
}

# control -> (record id, frame slot, low, top): value = clamp((word >> 8) - low, 0, top). Each is its
# record's own range (0x401f7f94 + 60 id: +4 slot, +8 min, +12 max) but the tunes' (the record: 4..124)
SLOTS = {
    "TUN1": (238, 25, 40, 48), "TUN2": (242, 31, 40, 48),                          # TUN1 TUN2, CC 40 44
    "WAV1": (239, 26, 0, 120), "WAV2": (243, 32, 0, 120),                          # WAV1 WAV2, CC 41 45
    "SUB1": (240, 29, 0, 100), "SUB2": (244, 35, 0, 100),                          # PD1 PD2, CC 42 46
    "SHP": (246, 28, 0, 100), "TRG": (250, 34, 0, 100),                            # OFS1 OFS2, CC 48 52
    "TRK1": (247, 27, 0, 1), "TRK2": (251, 33, 0, 1),                              # TBL1 TBL2, CC 49 53
    "SMD": (248, 37, 0, 3), "AM1": (249, 39, 0, 2), "AM2": (259, 46, 0, 2),        # MOD RSET TYPE, CC 50 51 62
    "LEV1": (241, 30, 0, 127), "LEV2": (245, 36, 0, 127),                          # LEV1 LEV2, CC 43 47
    "PW1": (252, 38, 0, 127), "PW2": (253, 40, 0, 127),                            # DRIF ATK, CC 55 56
    "DEP": (254, 41, 0, 127), "DEC": (255, 42, 0, 127),                            # HOLD DEC, CC 57 58
    "NLEV": (256, 43, 0, 127), "FRQ": (257, 44, 0, 127),                           # NLEV BASE, CC 59 60
    "RES": (258, 45, 0, 127), "OVR": (260, 47, 0, 127),                            # WDTH CHAR, CC 61 63
    "ATK": (261, 48, 0, 127), "DRFT": (262, 49, 0, 127),                           # MAST FINE, no CC
    "PWM1": (227, 50, 0, 127), "PWM2": (228, 51, 0, 127), "SPD1": (229, 52, 0, 127),   # FM Tone's spares,
    "SPD2": (230, 53, 0, 127), "NSH": (231, 54, 0, 127), "NCOL": (232, 55, 0, 127),    # no CC
    "NFAD": (233, 56, 0, 127), "SNC": (234, 57, 0, 127),
    "FIN1": (208, 58, 0, 127), "FIN2": (209, 59, 0, 127),                          # FM Tone's COFF AOFF
    "DET1": (210, 60, 0, 127), "DET2": (211, 61, 0, 127),                          # B1OF B2OF (to 0x7ffe)
    "SLI": (235, 62, 0, 127), "BND": (236, 63, 0, 127), "FTRK": (237, 64, 0, 127),  # KSA KSB1 KSB2
}
CC = {"TUN1": 40, "WAV1": 41, "SUB1": 42, "LEV1": 43, "TUN2": 44, "WAV2": 45, "SUB2": 46, "LEV2": 47,
      "SHP": 48, "TRK1": 49, "SMD": 50, "AM1": 51, "TRG": 52, "TRK2": 53, "PW1": 55, "PW2": 56,
      "DEP": 57, "DEC": 58, "NLEV": 59, "FRQ": 60, "RES": 61, "AM2": 62, "OVR": 63}   # WaveTone's
NO_LFO = ("SLI", "BND", "FTRK")           # their records' modulation mask is 0

# the name on the page (A4's; not unique: TUN on OSC1 and OSC2), where it is not the control's key
LABELS = {"TUN1": "TUN", "FIN1": "FIN", "DET1": "DET", "LEV1": "LEV", "WAV1": "WAV", "SUB1": "SUB",
          "PW1": "PW", "PWM1": "PWM", "TUN2": "TUN", "FIN2": "FIN", "DET2": "DET", "LEV2": "LEV",
          "WAV2": "WAV", "SUB2": "SUB", "PW2": "PW", "PWM2": "PWM", "NSH": "S&H", "NCOL": "COL",
          "NFAD": "FAD", "NLEV": "LEV", "FTRK": "TRK"}
LONG_NAMES = {
    "TUN1": "OSC1 Coarse Tune", "FIN1": "OSC1 Fine Tune", "DET1": "OSC1 Linear Detune", "LEV1": "OSC1 Level",
    "WAV1": "OSC1 Waveform", "SUB1": "OSC1 Sub Oscillator", "PW1": "OSC1 Pulsewidth", "PWM1": "OSC1 PWM Depth",
    "NSH": "Noise Sample & Hold", "NCOL": "Noise Color", "NFAD": "Noise Fade", "NLEV": "Noise Level",
    "SPD1": "OSC1 PWM Speed", "SPD2": "OSC2 PWM Speed", "TRK1": "OSC1 Keytrack", "TRK2": "OSC2 Keytrack",
    "TUN2": "OSC2 Coarse Tune", "FIN2": "OSC2 Fine Tune", "DET2": "OSC2 Linear Detune", "LEV2": "OSC2 Level",
    "WAV2": "OSC2 Waveform", "SUB2": "OSC2 Sub Oscillator", "PW2": "OSC2 Pulsewidth", "PWM2": "OSC2 PWM Depth",
    "AM1": "Osc1 AM", "SMD": "Sync Mode", "SNC": "Sync Amount", "BND": "Bend Depth", "AM2": "Osc2 AM",
    "TRG": "Oscillator Retrig", "SLI": "Note Slide Time", "DRFT": "Oscillator Drift",
    "FRQ": "Filter1 Frequency", "RES": "Filter1 Resonance", "OVR": "Filter1 Overdrive",
    "FTRK": "Filter1 Keytrack", "DEP": "Filter1 EnvF Depth", "ATK": "EnvF Attack", "DEC": "EnvF Decay",
    "SHP": "EnvF Shape",
}
# 2026-12-15: the ladder follows the FLTR page's envelope (dnfw.va.program envelope): our own ATK DEC SHP are read by
# nothing, kept (their records and slots) for a later control. Named "-" (Unused), so wr_lfo_mask leaves them out
SPARE = ("ATK", "DEC", "SHP")
LABELS.update({c: "-" for c in SPARE})
LONG_NAMES.update({c: "Unused" for c in SPARE})
# the FLTR envelope's times (dnfw.va.program envelope, vasynth.env): log2 of the 1/e time a quadratic in the knob up
# to TAU_KNEE, then a line; the attack's time A^2 (a + b A) seconds
TAU_Q = (-9.966, 0.34702, -0.003621)
TAU_KNEE, TAU_SLOPE = 44.0, 0.0551
TAU_AT_KNEE = TAU_Q[0] + TAU_Q[1] * TAU_KNEE + TAU_Q[2] * TAU_KNEE * TAU_KNEE
ATK_A, ATK_B = 4.163e-5, 3.673e-7
BOX = {"METAL": "METL", "FULLE": "FULE"}   # a choice's name in its box: four characters

# FM Tone's records (page 0) on slots 50..64, which a WaveTone sound has none of: this sound owns them
# (dnfw.waverider.coldfire slot_shim, canon_valid)
FM_SLOT_FIRST, FM_SLOT_LAST = 50, 64
FM_OWNED = ((208, 211), (227, 237))
UNUSED_RECORDS = tuple(sorted({*range(238, 263), *range(208, 212), *range(227, 238)}
                              - {r for r, _s, _lo, _t in SLOTS.values()}))      # none: all 40 are used

assert len(CONTROLS) == 40 and all(len(p) == 8 for p in PAGES.values()) and not UNUSED_RECORDS
assert set(CONTROLS) == set(SLOTS) == set(DEFAULTS) == set(LONG_NAMES)
assert sorted(s for _r, s, _l, _t in SLOTS.values()) == list(range(25, 65))


def label(c: str) -> str:
    return LABELS.get(c, c)


def is_choice(c: str) -> bool:
    return c in CHOICES


def knob(c: str, word: int) -> int:
    """a record word -> 0..127 over the control's span, as fmt.c fsc_kn reads it"""
    _rid, _slot, lo, top = SLOTS[c]
    v = min(max((word >> 8) - lo, 0), top)
    return v if top == 127 else (v * 254 + top) // (2 * top)


def option(c: str, k: int) -> int:
    """the option a 0..127 knob picks: (k n) >> 7"""
    n = len(CHOICES[c])
    return min((min(max(k, 0), 127) * n) >> 7, n - 1)


def rep_word(c: str, o: int) -> int:
    """the record word in the middle of option O's knob span: what a detent writes (fmt.c fsc_rep)"""
    _rid, _slot, lo, top = SLOTS[c]
    ks = [k for k in range(128) if option(c, k) == o]
    mid = (ks[0] + ks[-1]) // 2
    if top == 127:
        return (lo + mid) << 8
    return (lo + min(range(top + 1), key=lambda v: (abs((v * 254 + top) // (2 * top) - mid), v))) << 8


def value(c: str, word: int) -> int:
    """a record word -> the panel's value (the prototype's units): what the DSP is to read"""
    if is_choice(c):
        return option(c, knob(c, word))
    _rid, _slot, lo, top = SLOTS[c]
    v = min(max((word >> 8) - lo, 0), top) + lo
    return v - 64 if c in BIPOLAR else v


def word_of(c: str, v: int) -> int:
    """the panel's value -> the record word"""
    return rep_word(c, v) if is_choice(c) else (v + 64 if c in BIPOLAR else v) << 8


def default_words() -> dict[str, int]:
    """the words MACHINE SEL and TRK + CLEAR write (rec.c fsc_write_defaults)"""
    return {c: word_of(c, DEFAULTS[c]) for c in CONTROLS}


def c_header() -> str:
    """the tables csrc/ reads (wr_gen.h) behind wr_mach_va (dnfw.waverider.pages MACH_C), in page order"""
    q = chr(34)
    rows = [SLOTS[c] for c in CONTROLS]
    names: list[str] = []
    boxes: list[str] = []
    runs: dict[tuple, int] = {}                 # a list two controls share is written once
    at = []
    for c in CONTROLS:
        if not is_choice(c):
            at.append(0)
            continue
        if CHOICES[c] not in runs:
            runs[CHOICES[c]] = len(names)
            names += list(CHOICES[c])
            boxes += [BOX.get(n, n) for n in CHOICES[c]]
        at.append(runs[CHOICES[c]])
    if any(len(b) > 4 for b in boxes) or any(len(n) > 7 for n in names) or any(len(label(c)) > 5 for c in CONTROLS):
        raise ValueError("a VA name is too long for its box, the header or its label")
    dw = default_words()

    def arr(xs):
        return ", ".join(str(int(x)) for x in xs)
    return "\n".join([
        "/* the VA synth (dnfw.va.machines) */",
        f"#define VA_TYPE {TYPE}", f"#define VA_KIND {KIND}", f"#define VA_N {len(CONTROLS)}",
        f"#define VA_PAGES {len(PAGES)}",
        f"static const unsigned short va_rid[VA_N] = {{{arr(r for r, _s, _l, _t in rows)}}};",
        f"static const unsigned char va_slot[VA_N] = {{{arr(s for _r, s, _l, _t in rows)}}};",
        f"static const unsigned char va_lo[VA_N] = {{{arr(lo for _r, _s, lo, _t in rows)}}};",
        f"static const unsigned char va_top[VA_N] = {{{arr(t for _r, _s, _l, t in rows)}}};",
        f"static const unsigned char va_choices[VA_N] = {{{arr(len(CHOICES.get(c, ())) for c in CONTROLS)}}};",
        f"static const unsigned char va_choice_at[VA_N] = {{{arr(at)}}};",
        f"static const char va_choice_name[{len(names)}][8] = {{{', '.join(q + n + q for n in names)}}};",
        f"static const char va_choice_box[{len(boxes)}][5] = {{{', '.join(q + b + q for b in boxes)}}};",
        f"static const unsigned char va_bipolar[VA_N] = {{{arr(c in BIPOLAR for c in CONTROLS)}}};",
        f"static const unsigned short va_default[VA_N] = {{{arr(dw[c] for c in CONTROLS)}}};",
        "",
    ])
