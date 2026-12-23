"""(VA4 fork) Copied from synth-model src/vasynth/params.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

The machine's 40 parameters, in DN2 knob units, in the agreed page order (DESIGN.md, "UI pages").

PARAMS is in slot order: page 1 knobs A-H, then page 2, ... page 5. This order (and each range)
is frozen at the first release, as saved sounds store values by slot.

Each parameter has:
- `name`: unique internal key (code, tests, patches);
- `short`: the name on its page (A4's short name, so not unique: TUN on OSC1 and OSC2);
- `long`: the A4 manual's long name (OS 1.56 ch. 14 / Appendix D), shown in the DN2's lists.

Choices are stored as indices; `patch()` also accepts their names.
"""
from __future__ import annotations

from dataclasses import dataclass

WAV1 = ("SAW", "TPUL", "PULS", "TRI", "FDB", "OFF")
WAV2 = ("SAW", "TPUL", "PULS", "TRI", "OFF")
SUB = ("OFF", "1OCT", "2OCT", "2PUL", "5TH")
SMD = ("OFF", "2>1", "1>2", "METAL")
SHP = ("LIN", "EXPD", "EXPA", "EXP", "FULL", "FULLE")
ONOFF = ("OFF", "ON")
KTRK = ("ON", "FIX2", "FIX")     # 2026-12-18: both follow the keys / OSC2 fixed / both fixed (A4: a TRK each)
# 2026-12-18: ENV2's destinations (an AD envelope, DEP bipolar), what each block reads
# (Eugene 2026-12-18: "the most flexibility": every knob read each block, by page; only ever appended to)
DST2 = ("PIT", "PIT1", "PIT2", "DET1", "LEV1", "PW1", "PWM1", "S&H", "NCOL", "NLEV", "SPD1", "SPD2",
        "DET2", "LEV2", "PW2", "PWM2", "SNC", "DRFT", "FRQ", "RES", "OVR", "DEP")

PAGES = ("OSC1", "NOISE", "OSC2", "O1&2", "FILTER", "ENV2")
KNOBS = "ABCDEFGH"


@dataclass(frozen=True)
class P:
    name: str
    short: str
    long: str
    lo: int
    hi: int
    default: int
    choices: tuple[str, ...] = ()
    page: int = 0               # 1..5, filled in below
    knob: str = ""              # A..H


_LAYOUT: tuple[tuple[P, ...], ...] = (
    (  # 1 OSC1
        P("TUN1", "TUN", "OSC1 Coarse Tune", -60, 60, 0),
        P("FIN1", "FIN", "OSC1 Fine Tune", -64, 63, 0),
        P("DET1", "DET", "OSC1 Linear Detune", 0, 127, 0),
        P("LEV1", "LEV", "OSC1 Level", 0, 127, 100),
        P("WAV1", "WAV", "OSC1 Waveform", 0, 5, 0, WAV1),
        P("SUB1", "SUB", "OSC1 Sub Oscillator", 0, 4, 0, SUB),
        P("PW1", "PW", "OSC1 Pulsewidth", -64, 63, 0),
        P("PWM1", "PWM", "OSC1 PWM Depth", 0, 127, 0),
    ),
    (  # 2 NOISE (+ PWM speeds and keytracks, agreed 2026-12-12)
        P("NSH", "S&H", "Noise Sample & Hold", 0, 127, 127),
        P("NCOL", "COL", "Noise Color", -64, 63, 0),
        P("NFAD", "FAD", "Noise Fade", -64, 63, 0),
        P("NLEV", "LEV", "Noise Level", 0, 127, 0),
        P("SPD1", "SPD1", "OSC1 PWM Speed", 0, 127, 40),
        P("SPD2", "SPD2", "OSC2 PWM Speed", 0, 127, 46),
        P("KTRK", "KTRK", "Oscillator Keytrack", 0, 2, 0, KTRK),
        None,
    ),
    (  # 3 OSC2
        P("TUN2", "TUN", "OSC2 Coarse Tune", -60, 60, 0),
        P("FIN2", "FIN", "OSC2 Fine Tune", -64, 63, 0),
        P("DET2", "DET", "OSC2 Linear Detune", 0, 127, 0),
        P("LEV2", "LEV", "OSC2 Level", 0, 127, 0),
        P("WAV2", "WAV", "OSC2 Waveform", 0, 4, 0, WAV2),
        P("SUB2", "SUB", "OSC2 Sub Oscillator", 0, 4, 0, SUB),
        P("PW2", "PW", "OSC2 Pulsewidth", -64, 63, 0),
        P("PWM2", "PWM", "OSC2 PWM Depth", 0, 127, 0),
    ),
    (  # 4 O1&2
        P("AM1", "AM1", "Osc1 AM", 0, 1, 0, ONOFF),
        P("SMD", "SMD", "Sync Mode", 0, 3, 0, SMD),
        P("SNC", "SNC", "Sync Amount", 0, 127, 127),
        P("BND", "BND", "Bend Depth", -64, 63, 0),
        P("AM2", "AM2", "Osc2 AM", 0, 1, 0, ONOFF),
        P("TRG", "TRG", "Oscillator Retrig", 0, 1, 0, ONOFF),
        P("SLI", "SLI", "Note Slide Time", 0, 127, 0),
        P("DRFT", "DRFT", "Oscillator Drift", 0, 127, 24),          # ours, not the A4's
    ),
    (  # 5 FILTER (the ladder; its envelope is the FLTR page's since 2026-12-15)
        P("FRQ", "FRQ", "Filter1 Frequency", 0, 127, 127),
        P("RES", "RES", "Filter1 Resonance", 0, 127, 25),
        P("OVR", "OVR", "Filter1 Overdrive", -64, 63, 0),
        P("FTRK", "TRK", "Filter1 Keytrack", -64, 63, 0),
        P("DEP", "DEP", "Filter1 EnvF Depth", -64, 63, 0),
        None, None, None,
    ),
    (  # 6 ENV2 (2026-12-18): A4's ENV2 page's places (ATK DEC .. DST DEP); attack and decay, one destination
        P("ATK2", "ATK", "Env2 Attack", 0, 100, 0),
        P("DEC2", "DEC", "Env2 Decay", 0, 127, 40),
        None, None, None, None,
        P("DST2", "DST", "Env2 Destination A", 0, len(DST2) - 1, 0, DST2),
        P("DEP2", "DEP", "Env2 Depth A", -64, 63, 0),
    ),
)

PARAMS: tuple[P, ...] = tuple(
    P(**{**p.__dict__, "page": pg + 1, "knob": KNOBS[k]})
    for pg, row in enumerate(_LAYOUT) for k, p in enumerate(row) if p
)
BY_NAME = {p.name: p for p in PARAMS}
assert len(PARAMS) == 40 and len(BY_NAME) == 40
assert all(len(row) == 8 for row in _LAYOUT)   # None: an empty place


# the ladder's own AD envelope before 2026-12-15 (no knobs now): render reads them when it is given no FLTR envelope,
# so the old clips and their tests still play
LEGACY = {"ATK": P("ATK", "ATK", "EnvF Attack", 0, 127, 0), "DEC": P("DEC", "DEC", "EnvF Decay", 0, 127, 64),
          "SHP": P("SHP", "SHP", "EnvF Shape", 0, 5, 1, SHP)}


def patch(**kw) -> dict[str, int]:
    """Defaults, overridden by kw (ints or choice names); clamped to each range. TRK1 / TRK2 (before 2026-12-18) map
    to KTRK; ATK DEC SHP are LEGACY's."""
    out = {p.name: p.default for p in (*PARAMS, *LEGACY.values())}
    if "TRK1" in kw or "TRK2" in kw:
        t1, t2 = kw.pop("TRK1", 1), kw.pop("TRK2", 1)
        t1, t2 = (ONOFF.index(t) if isinstance(t, str) else t for t in (t1, t2))
        assert t1 or not t2, "OSC1 fixed with OSC2 following: no KTRK setting (swap the oscillators)"
        kw["KTRK"] = 0 if t1 and t2 else 1 if t1 else 2
    for k, v in kw.items():
        p = BY_NAME.get(k) or LEGACY[k]
        if isinstance(v, str):
            v = p.choices.index(v)
        out[k] = max(p.lo, min(p.hi, int(round(v))))
    return out
