"""The VA's factory sounds: [SYN] held and [UP] / [DOWN] on a VA track step through them (rec.c va_preset_step).

Each is the prototype's audition patch of that name (synth-model, vasynth.audition) where there is one, as a difference
from the machine's DEFAULTS, then the AMP page's ATK DEC SUS REL (stock's scale) and VOICE SETUP's VOICES. The stock FLTR
page, VOL, pan and the sends stay as they are. `notes` and `amp` (seconds) are for the reference clips (scripts/va_clips.py)."""
from __future__ import annotations

from . import machines as VM

AMP_RECORDS = (62, 64, 65, 66)                   # ATK DEC SUS REL: words 0 .. 0x7f00
AMP_MODE = (73, 0x100)                           # MODE: ADSR
AMP_STOCK = (8, 32, 96, 24)                      # their records' own defaults

PRESETS = (
    ("INIT", {}, AMP_STOCK, 1),
    ("ACID BASS", dict(WAV1="TPUL", PW1=-10, FRQ=38, RES=104, DEP=44, DEC=46, SHP="EXPD", OVR=22, SLI=40), (0, 50, 90, 12), 1),
    ("SUB BASS", dict(WAV1="PULS", SUB1="1OCT", FRQ=52, DEP=24, DEC=52, SHP="EXPD"), (0, 55, 100, 16), 1),
    ("DRIVE BASS", dict(SUB1="1OCT", FRQ=60, RES=50, OVR=50, DEP=30, DEC=50, SHP="EXPD"), (0, 50, 90, 12), 1),
    ("SYNC LEAD", dict(LEV1=30, LEV2=100, TUN2=7, BND=30, SMD="2>1", FRQ=104, RES=30, OVR=14, SLI=70, DRFT=30),
     (0, 50, 100, 24), 1),
    ("SOFT SYNC", dict(LEV1=30, LEV2=100, TUN2=7, BND=30, SMD="2>1", SNC=70, FRQ=104, RES=30, OVR=14, SLI=70, DRFT=30),
     (0, 50, 100, 24), 1),
    ("SLOW PAD", dict(PW1=30, PWM1=40, SPD1=30, LEV2=100, FIN2=6, DET2=24, PWM2=30, SPD2=36, FRQ=74, RES=20, DEP=18,
                      ATK=84, DEC=104, DRFT=64), (70, 90, 100, 75), 4),
    ("PWM STRINGS", dict(WAV1="PULS", LEV1=64, PWM1=70, SPD1=56, WAV2="PULS", LEV2=60, PWM2=62, SPD2=63, FIN2=8, FRQ=86, RES=10,
                         DRFT=48), (50, 90, 108, 65), 4),
    ("MINOR CHORD", dict(TUN1=7, SUB1="5TH", LEV2=90, TUN2=3, FRQ=88, RES=34, DEP=20, DEC=70), (0, 60, 90, 30), 1),
    ("METAL BELL", dict(WAV1="PULS", LEV2=80, TUN2=19, FIN2=23, AM1="ON", SMD="METAL", SNC=90, FRQ=112, RES=20, DEP=10,
                        DEC=60), (0, 70, 0, 60), 2),
    ("FDBK KICK", dict(WAV1="FDB", LEV1=118, WAV2="TRI", LEV2=110, BND=40, SLI=26, FRQ=58, RES=84, DEP=30, DEC=30,
                       TRG="ON"), (0, 45, 0, 20), 1),
    ("NOISE SNARE", dict(WAV1="TRI", BND=22, SLI=18, NLEV=115, NCOL=24, NFAD=34, FRQ=104, RES=20, DEC=24, TRG="ON"),
     (0, 40, 0, 20), 1),
    ("SELF OSC", dict(LEV1=20, FRQ=20, RES=124, FTRK=32, DEP=40, ATK=70, DEC=90, DRFT=20), (0, 80, 110, 60), 1),
)
NAMES = tuple(n for n, *_r in PRESETS)


def panel(k: int) -> dict[str, int]:
    """preset K's 40 controls in the prototype's units"""
    knobs = {c: VM.CHOICES[c].index(v) if isinstance(v, str) else v for c, v in PRESETS[k][1].items()}
    assert set(knobs) <= set(VM.CONTROLS), PRESETS[k][0]
    return {**VM.DEFAULTS, **knobs}


def words(k: int) -> dict[str, int]:
    return {c: VM.word_of(c, v) for c, v in panel(k).items()}


def c_header() -> str:
    """wr_gen.h: a preset's bytes are its 40 words' high bytes in page order, ATK DEC SUS REL, VOICES"""
    rows = []
    for k, (name, _knobs, amp, voices) in enumerate(PRESETS):
        w = words(k)
        assert len(name) <= 13 and all(not x & 0xFF and 0 <= x <= 0x7F00 for x in w.values()) and 1 <= voices <= 16
        rows.append("{" + ", ".join(str(x) for x in (*(w[c] >> 8 for c in VM.CONTROLS), *amp, voices)) + "}")
    q = chr(34)
    return "\n".join([
        "/* the VA's factory sounds (dnfw.va.presets) */",
        f"#define VA_PRESETS {len(PRESETS)}", f"#define VA_AMPS {len(AMP_RECORDS)}",
        f"#define VA_AMP_MODE_ID {AMP_MODE[0]}", f"#define VA_AMP_MODE {AMP_MODE[1]}",
        f"static const unsigned char va_amp_rid[VA_AMPS] = {{{', '.join(map(str, AMP_RECORDS))}}};",
        f"static const unsigned char va_preset[VA_PRESETS][VA_N + VA_AMPS + 1] = {{{', '.join(rows)}}};",
        f"static const char *const va_preset_name[VA_PRESETS] = {{{', '.join(q + n + q for n in NAMES)}}};", ""])
