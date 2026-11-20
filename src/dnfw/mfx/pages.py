"""The Monomachine effects' names on the FLTR page (docs/mfx.md).

An effect's FLTR page is Multi-Mode's page (`dnfw.mfx.coldfire`): the same records, which the
DSP side reads as that effect's controls (`dnfw.mfx.program`). While the active track's filter
is one of them, `mfx_names` (csrc/waverider/page.c, from the UI loop's poll, as `wr_names` does
for our machines) points the records at that effect's names, so the page, the LFO and
modulation destination lists and the header's parameter line all say what the knob does; the
stock pointers go back as soon as it is none of them. This is PING's mechanism (v0.4..v0.44,
dnfw.ping.pages), with the Monomachine's own parameter names.

                 A    B    C    D   /  E   F   G    H
    CHORUS       DEL  DEP  SPD  MIX /  LP  HP  TRIG FB
    FLANGER      DEL  DEP  SPD  MIX /  LP  HP  TRIG FB
    PHASER       CNTR DEP  SPD  MIX /  LP  HP  TRIG FB
    RING MOD     WAVE PTCH FINE MIX /  LP  HP  TRIG KTRK
    REVERB       DEC  DAMP GATE MIX /  LP  HP  TRIG -

On page 2 the envelope's delay and key tracking do nothing on an effect and read `-`; BASE and
WDTH (the page's second, fixed band filter) still apply after it.
"""

from __future__ import annotations

from . import program as X

# record ids (the stock parameter table): Multi-Mode's and the filter envelope's
FREQ, RESO, TYPE, EDEL, ATK, DEC, SUS, REL, DEPTH, KEYT = 36, 37, 38, 44, 45, 46, 47, 48, 49, 51
_TONE = {FREQ: ("Lowpass", "LP"), RESO: ("Highpass", "HP"), TYPE: ("Trig Restart", "TRIG"),
         EDEL: ("Unused", "-"), KEYT: ("Unused", "-")}
_SWEPT = {DEC: ("Sweep Depth", "DEP"), SUS: ("Sweep Speed", "SPD"), REL: ("Dry/Wet Mix", "MIX"),
          DEPTH: ("Feedback", "FB")}
SETS = {                  # filter type -> {record id: (long name, short name)}, short <= 5
    X.CHORUS: {ATK: ("Delay Time", "DEL"), **_SWEPT, **_TONE},
    X.FLANGER: {ATK: ("Delay Time", "DEL"), **_SWEPT, **_TONE},
    X.PHASER: {ATK: ("Sweep Center", "CNTR"), **_SWEPT, **_TONE},
    X.RINGMOD: {ATK: ("Carrier Wave", "WAVE"), DEC: ("Carrier Pitch", "PTCH"), SUS: ("Carrier Fine", "FINE"),
                REL: ("Dry/Wet Mix", "MIX"), DEPTH: ("Key Track", "KTRK"), **_TONE},
    X.REVERB: {ATK: ("Decay Time", "DEC"), DEC: ("Damping", "DAMP"), SUS: ("Gate Time", "GATE"),
               REL: ("Dry/Wet Mix", "MIX"), DEPTH: ("Unused", "-"), **_TONE},
}

# the TRIG cell (Multi-Mode's Filter Type, record 38) as text, halves of its range, as the DSP
# reads it (dnfw.mfx.program: its upper half is ON)
TYPE_ID = TYPE
TYPE_TEXT = {t: ("OFF", "ON") for t in SETS}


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
            f"#define MFX_TYPE_ID {TYPE_ID}\n"
            f"static const char mfx_type_text[2][4] = {{{q}OFF{q}, {q}ON{q}}};\n")
