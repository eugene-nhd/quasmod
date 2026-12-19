"""The VA's factory sounds: [SYN] held and [UP] / [DOWN] on a VA track step through them (rec.c va_preset_step).

Each is the prototype's audition patch of that name (synth-model, vasynth.audition) where there is one, as a difference
from the machine's DEFAULTS, then the AMP page's ATK DEC SUS REL (stock's scale) and VOICE SETUP's VOICES (0: DYN, shared; Eugene 2026-12-14: four tracks at 4 reserved all 16, stock tracks had none). The stock FLTR
page, VOL, pan and the sends stay as they are. The AMP's numbers give the clips' times on
stock's envelope as measured in the emulator (2026-12-14): decay and release fall to 1/e in 9 ms at 10, 45 at 20, 141 at 32,
306 at 44, 957 at 70, 1775 at 90; the attack is a line, about 0.15 s at 50, 0.33 at 70, 0.62 at 90 (FDBK KICK's 20: Eugene's ear). `notes` and `amp` (seconds) are for the reference clips (scripts/va_clips.py)."""
from __future__ import annotations

import math

from . import machines as VM

AMP_RECORDS = (62, 64, 65, 66)                   # ATK DEC SUS REL: words 0 .. 0x7f00
AMP_MODE = (73, 0x100)                           # MODE: ADSR
AMP_STOCK = (8, 32, 96, 24)                      # their records' own defaults
# 2026-12-15: the ladder follows the FLTR page's envelope (dnfw.va.program envelope): each preset sets its ATK DEC SUS
# REL (records 45..48, frame slots 71..74), converted from the preset's old own ATK / DEC / SHP (the same times, SUS 0,
# REL = DEC: as before, the ladder falls whatever the key does)
FLT_RECORDS = (45, 46, 47, 48)

PRESETS = (
    ("INIT", {}, AMP_STOCK, 1),
    ("ACID BASS", dict(WAV1="TPUL", PW1=-10, FRQ=38, RES=104, DEP=44, OVR=22, SLI=40), (0, 23, 89, 10), 1),
    ("SUB BASS", dict(WAV1="PULS", SUB1="1OCT", FRQ=52, DEP=24), (0, 25, 102, 13), 1),
    ("DRIVE BASS", dict(SUB1="1OCT", FRQ=60, RES=50, OVR=50, DEP=30), (0, 23, 89, 10), 1),
    ("SYNC LEAD", dict(LEV1=30, LEV2=100, TUN2=7, BND=30, SMD="2>1", FRQ=104, RES=30, OVR=14, SLI=70, DRFT=30,
                       DST2="PIT2", DEP2=24, DEC2=69),        # 2026-12-19: ENV2 sweeps the synced pitch (DEC2 40 -> 69: the DN2 law, same time)
     (0, 28, 102, 14), 1),
    ("SOFT SYNC", dict(LEV1=30, LEV2=100, TUN2=7, BND=30, SMD="2>1", SNC=70, FRQ=104, RES=30, OVR=14, SLI=70, DRFT=30),    # (2026-12-19: no ENV2, Eugene: raspy)
     (0, 28, 102, 14), 1),
    ("SLOW PAD", dict(PW1=30, PWM1=40, SPD1=30, LEV2=100, FIN2=6, DET2=24, PWM2=30, SPD2=36, FRQ=74, RES=20, DEP=18,
                      DRFT=64), (117, 54, 102, 49), 0),
    ("PWM STRINGS", dict(WAV1="PULS", LEV1=64, PWM1=70, SPD1=56, WAV2="PULS", LEV2=60, PWM2=62, SPD2=63, FIN2=8, FRQ=86, RES=10,
                         DRFT=48), (75, 54, 108, 44), 0),
    ("MINOR CHORD", dict(TUN1=7, SUB1="5TH", LEV2=90, TUN2=3, FRQ=88, RES=34, DEP=20), (0, 28, 102, 21), 1),
    ("METAL BELL", dict(WAV1="PULS", LEV2=80, TUN2=19, FIN2=23, AM1="ON", SMD="METAL", SNC=90, FRQ=112, RES=20, DEP=10), (0, 33, 0, 30), 0),
    ("FDBK KICK", dict(WAV1="FDB", LEV1=90, WAV2="TRI", LEV2=127, BND=55, SLI=36, FRQ=48, RES=55, DEP=30,
                       TRG="ON"), (0, 28, 0, 14), 1),          # 2026-12-18, Eugene picked clip E (fatter)
    ("FIX KICK", dict(WAV1="FDB", LEV1=90, WAV2="TRI", LEV2=127, BND=55, SLI=36, FRQ=48, RES=55, DEP=30, TRG="ON",
                      KTRK="FIX", TUN1=-24, TUN2=-24, DST2="PIT", DEP2=30, DEC2=33), (0, 28, 0, 14), 1),
    # (2026-12-19: Eugene's test 7 on va-env4: FDBK KICK at one pitch whatever the trig's note, ENV2 dropping it)
    ("NOISE SNARE", dict(WAV1="TRI", BND=22, SLI=18, NLEV=115, NCOL=24, NFAD=34, FRQ=104, RES=20, TRG="ON"),
     (0, 20, 0, 13), 1),
    ("SELF OSC", dict(LEV1=20, FRQ=20, RES=124, FTRK=32, DEP=40, DRFT=20), (0, 41, 114, 28), 1),
)
NAMES = tuple(n for n, *_r in PRESETS)


def panel(k: int) -> dict[str, int]:
    """preset K's 40 controls in the prototype's units"""
    knobs = {c: VM.CHOICES[c].index(v) if isinstance(v, str) else v for c, v in PRESETS[k][1].items()}
    assert set(knobs) <= set(VM.CONTROLS), PRESETS[k][0]
    return {**VM.DEFAULTS, **knobs}


def _ktime(v: float, lo: float, hi: float) -> float:
    return lo * (hi / lo) ** (v / 127.0)


def _tau(v: float) -> float:
    l2 = (VM.TAU_Q[0] + (VM.TAU_Q[1] + VM.TAU_Q[2] * v) * v if v <= VM.TAU_KNEE
          else VM.TAU_AT_KNEE + VM.TAU_SLOPE * (v - VM.TAU_KNEE))
    return 2.0 ** l2


def _attack(v: float) -> float:
    return v * v * (VM.ATK_A + VM.ATK_B * v)


# each preset's FLTR envelope (ATK DEC SUS REL, 0..127): 2026-12-15 its old own envelope's times on the FLTR envelope's
# law (SUS 0, REL = DEC); 2026-12-18 frozen here, as ENV2 took those knobs' records; SLOW PAD's ATK by ear (Eugene)
# 2026-12-19: DEC and REL moved so each decay's half-time stays (the measured fall: 1.77x the 1/e time, aimed below 0)
# 2026-12-19 (later): on the DN2's own envelope now (its tables): each value moved again to keep its half-time
# (2 -> 3, 11 -> 13, 14 -> 18, 16 -> 23, 19 -> 30, 30 -> 55, 49 -> 75; ATK 28 -> 25; 4, 9 and ATK 8 kept)
FLTR = {"INIT": (0, 23, 0, 23), "ACID BASS": (0, 9, 0, 9), "SUB BASS": (0, 13, 0, 13), "DRIVE BASS": (0, 13, 0, 13),
        "SYNC LEAD": (0, 23, 0, 23), "SOFT SYNC": (0, 23, 0, 23), "SLOW PAD": (25, 75, 0, 75),
        "PWM STRINGS": (0, 23, 0, 23), "MINOR CHORD": (0, 30, 0, 30), "METAL BELL": (0, 18, 0, 18),
        "FDBK KICK": (0, 4, 0, 4), "FIX KICK": (0, 4, 0, 4), "NOISE SNARE": (0, 3, 0, 3), "SELF OSC": (8, 55, 0, 55)}


def fltr(k: int) -> tuple[int, int, int, int]:
    """preset K's FLTR envelope (ATK DEC SUS REL, 0..127)"""
    return FLTR[PRESETS[k][0]]


def words(k: int) -> dict[str, int]:
    return {c: VM.word_of(c, v) for c, v in panel(k).items()}


def c_header() -> str:
    """wr_gen.h: a preset's bytes are its 40 words' high bytes in page order, AMP's ATK DEC SUS REL, FLTR's, VOICES"""
    rows = []
    for k, (name, _knobs, amp, voices) in enumerate(PRESETS):
        w = words(k)
        assert len(name) <= 13 and all(not x & 0xFF and 0 <= x <= 0x7F00 for x in w.values()) and 0 <= voices <= 16
        rows.append("{" + ", ".join(str(x) for x in (*(w[c] >> 8 for c in VM.CONTROLS), *amp, *fltr(k), voices)) + "}")
    q = chr(34)
    return "\n".join([
        "/* the VA's factory sounds (dnfw.va.presets) */",
        f"#define VA_PRESETS {len(PRESETS)}", f"#define VA_AMPS {len(AMP_RECORDS)}",
        f"#define VA_AMP_MODE_ID {AMP_MODE[0]}", f"#define VA_AMP_MODE {AMP_MODE[1]}",
        f"static const unsigned char va_amp_rid[VA_AMPS] = {{{', '.join(map(str, AMP_RECORDS))}}};",
        f"#define VA_FLTS {len(FLT_RECORDS)}",
        f"static const unsigned char va_flt_rid[VA_FLTS] = {{{', '.join(map(str, FLT_RECORDS))}}};",
        f"static const unsigned char va_preset[VA_PRESETS][VA_N + VA_AMPS + VA_FLTS + 1] = {{{', '.join(rows)}}};",
        f"static const char *const va_preset_name[VA_PRESETS] = {{{', '.join(q + n + q for n in NAMES)}}};", ""])
