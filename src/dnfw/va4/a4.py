"""VA4's converter: Analog Four sounds (SysEx, .afsnd) -> VA4 (notes/VA4.md, LAYOUT).

Forked 2026-12-20 from synth-model vasynth/a4.py at a679e01 (the va lane's; Eugene: "VA4 is a separate synth from VA").
port() below is that file's, unchanged; va4() adds what VA4 has and VA lacks. Its original docstring:

Analog Four sounds (SysEx, .afsnd) -> the VA's panel (2026-12-19, Eugene: "try porting the analog four presets").

The layout: kimasendorf/elektron-analog-four-sound-sysex (A4 OS 1.40A, 415-byte messages; ref/a4-sound-sysex.md, local
only, no licence). Its addresses are the raw SysEx bytes; from byte 10 the data is 8-in-7 packed (a byte of high bits,
then seven), so `byte(a)` is raw[a] with its high bit put back. OS 1.5x sounds are 434 bytes: the same addresses up to the
footer [Likely: identical headers, every enumerated field in range]; their 19 extra bytes are not read.

`port(msg)` gives the VA's controls (the prototype's units, vasynth.params), the DN2's AMP and FLTR envelopes (0..127,
copied: the A4's times are not the DN2's), and what had no place (`lost`)."""
from __future__ import annotations

import pathlib
import zipfile

A4_WAV = ("SAW", "TPUL", "PULS", "TRI", "INL", "INR", "FDB", "OFF")   # osc2's 6 is NEI (noise) on the A4
SUB = ("OFF", "1OCT", "2OCT", "2PUL", "5TH")
# the A4's sync modes in its order, as our names: its 1 slaves OSC2 to OSC1, as our "2>1" (2026-12-19: the packs' tunes
# say so: every 1 has OSC2 the higher, the slave; JUNO BRASS# a fourth flat with it read the other way, Eugene)
SMD = ("OFF", "2>1", "1>2", "METAL")
# the A4's modulation destinations (byte values) that the VA's ENV2 can take
A4_DST = {0x12: "PIT1", 0x13: "PIT2", 0x14: "PIT", 0x02: "DET1", 0x03: "DET2", 0x06: "LEV1", 0x07: "LEV2",
          0x0C: "PW1", 0x0D: "PW2", 0x10: "PWM1", 0x11: "PWM2", 0x0E: "SPD1", 0x0F: "SPD2", 0x15: "S&H",
          0x64: "NCOL", 0x17: "NLEV", 0x1B: "SNC", 0x22: "FRQ", 0x2C: "FRQ", 0x23: "RES", 0x24: "OVR", 0x26: "DEP"}
NONE = 0x60
# the A4's LFO destinations -> what a DN2 LFO on a VA track can take: our controls (names) and the DN2's own filter and amp
LFO_DST = {**{d: n for d, n in A4_DST.items() if n not in ("PIT", "PIT1", "PIT2")},
           0x27: "F2FRQ", 0x28: "F2RES", 0x2B: "F2ENV", 0x30: "PAN", 0x31: "VOL",
           0x2D: "CHR", 0x2E: "DELS", 0x2F: "REVS", 0x12: "FIN1", 0x13: "FIN2", 0x14: "FIN1",
           0x15: "NSH",   # (ENV2 calls the noise S&H "S&H"; the knob is NSH)
           # 2026-12-20: from the A4's routing table (kimasendorf/elektron-analog-four-sound-sysex, OS 1.40A): the
           # noise fade, the FLTR and AMP envelopes' stages (a DN2 LFO reaches them; the ladder follows FLTR's), and
           # LFO1's own settings (resolved below: only a later DN2 LFO may move an earlier one, docs/modulation-mask.md)
           0x16: "NFAD", 0x33: "FATK", 0x36: "FDEC", 0x39: "FSUS", 0x3C: "FREL",
           0x35: "AATK", 0x38: "ADEC", 0x3B: "ASUS", 0x3E: "AREL",
           0x4C: "L1SPD", 0x4E: "L1MUL", 0x50: "L1FAD", 0x52: "L1SPH", 0x5C: "L1DEP", 0x5D: "L1DEP"}
# every A4 destination by name (that table), for what is left out
A4_NAMES = {0x02: "OSC1 DET", 0x03: "OSC2 DET", 0x04: "OSC1 KTRK", 0x05: "OSC2 KTRK", 0x06: "OSC1 LEV", 0x07: "OSC2 LEV",
            0x08: "OSC1 WAV", 0x09: "OSC2 WAV", 0x0A: "OSC1 SUB", 0x0B: "OSC2 SUB", 0x0C: "OSC1 PW", 0x0D: "OSC2 PW",
            0x0E: "OSC1 PWM SPD", 0x0F: "OSC2 PWM SPD", 0x10: "OSC1 PWM DEP", 0x11: "OSC2 PWM DEP", 0x12: "OSC1 PITCH",
            0x13: "OSC2 PITCH", 0x14: "PITCH", 0x15: "NOISE S&H", 0x16: "NOISE FADE", 0x17: "NOISE LEV", 0x18: "OSC1 AM",
            0x19: "OSC2 AM", 0x1A: "SYNC MODE", 0x1B: "SYNC AMT", 0x1C: "BEND DEPTH", 0x1D: "SLIDE TIME",
            0x1F: "VIBRATO FADE", 0x20: "VIBRATO SPEED", 0x21: "VIBRATO DEPTH", 0x22: "F1 FRQ", 0x23: "F1 RES",
            0x24: "OVERDRIVE", 0x26: "F1 ENV DEP", 0x27: "F2 FRQ", 0x28: "F2 RES", 0x2B: "F2 ENV DEP", 0x2C: "F1+F2 FRQ",
            0x2D: "CHORUS SEND", 0x2E: "DELAY SEND", 0x2F: "REVERB SEND", 0x30: "PAN", 0x31: "VOLUME", 0x32: "ACCENT",
            0x33: "ENVF ATK", 0x34: "ENV2 ATK", 0x35: "AMP ATK", 0x36: "ENVF DEC", 0x37: "ENV2 DEC", 0x38: "AMP DEC",
            0x39: "ENVF SUS", 0x3A: "ENV2 SUS", 0x3B: "AMP SUS", 0x3C: "ENVF REL", 0x3D: "ENV2 REL", 0x3E: "AMP REL",
            0x3F: "ENVF SHAPE", 0x40: "ENV2 SHAPE", 0x41: "AMP SHAPE", 0x48: "ENVF DEP A", 0x49: "ENVF DEP B",
            0x4A: "ENV2 DEP A", 0x4B: "ENV2 DEP B", 0x4C: "LFO1 SPD", 0x4E: "LFO1 MUL", 0x50: "LFO1 FADE",
            0x52: "LFO1 PHASE", 0x5C: "LFO1 DEP A", 0x5D: "LFO1 DEP B", 0x61: "OSC1 FM", 0x62: "OSC2 FM", 0x63: "OSC FM",
            0x64: "NOISE COLOR"}


def messages(path: str | pathlib.Path) -> list[bytes]:
    """every sound message in a .syx file, or the one in an .afsnd"""
    p = pathlib.Path(path)
    if p.suffix == ".afsnd":
        with zipfile.ZipFile(p) as z:
            raw = z.read([n for n in z.namelist() if n != "manifest.json"][0])
        return [raw]
    b, out, i = p.read_bytes(), [], 0
    while (s := b.find(b"\xf0", i)) >= 0:
        e = b.find(b"\xf7", s)
        out.append(b[s:e + 1])
        i = e + 1
    return out


class Sound:
    def __init__(self, raw: bytes):
        assert raw[:5] == b"\xf0\x00\x20\x3c\x06" and len(raw) in (415, 434), len(raw)
        self.raw = raw

    def byte(self, a: int) -> int:
        g = 10 + 8 * ((a - 10) // 8)
        k = a - g
        assert k > 0, a
        return self.raw[a] | ((self.raw[g] >> (7 - k)) & 1) << 7

    def s7(self, a: int) -> int:
        """a -64..63 knob (0x40 its middle)"""
        return (self.byte(a) & 0x7F) - 64

    def fine(self, a: int) -> int:
        """FIN: a signed byte, steps of 2 (the table's 02 = +1)"""
        v = self.byte(a)
        v = v - 256 if v >= 128 else v
        return max(-64, min(63, round(v / 2)))

    def depth(self, hi: int) -> float:
        """an envelope's or LFO's depth: -128 .. 127.99"""
        lo = hi + 1 if (hi + 1 - 10) % 8 else hi + 2     # the next data byte (not a byte of high bits)
        return ((self.byte(hi) << 8 | self.byte(lo)) - 0x4000) / 128.0

    @property
    def name(self) -> str:
        return bytes(self.byte(a) for a in range(24, 41) if (a - 10) % 8).split(b"\0")[0].decode("ascii", "replace").strip()


def _fold(v: int) -> int:
    """a tune beyond our +-60 (WaveTone's range, 2026-12-20; was +-24) moved by octaves into it"""
    while v > 60:
        v -= 12
    while v < -60:
        v += 12
    return v


def _c(v: float, lo: int, hi: int) -> int:
    return int(max(lo, min(hi, round(v))))


def port(raw: bytes) -> dict:
    s = Sound(raw)
    b, lost = s.byte, []
    w1, w2 = A4_WAV[b(61) & 7], A4_WAV[b(63) & 7]
    if w1 in ("INL", "INR") or w2 in ("INL", "INR"):
        lost.append("audio input as an oscillator")
    if w2 == "FDB":
        lost.append("OSC2 noise wave (NEI): OFF")
        w2 = "OFF"
    p = dict(TUN1=_fold(s.s7(43)), FIN1=s.fine(44), DET1=_c(abs(s.s7(47)) * 2, 0, 127), LEV1=b(56) & 0x7F,
             WAV1=w1 if w1 not in ("INL", "INR") else "OFF", SUB1=SUB[min(b(65), 4)], PW1=s.s7(70), SPD1=b(75) & 0x7F,
             PWM1=b(79) & 0x7F, AM1=b(97) & 1,
             TUN2=_fold(s.s7(45)), FIN2=s.fine(46), DET2=_c(abs(s.s7(49)) * 2, 0, 127), LEV2=b(59) & 0x7F,
             WAV2=w2 if w2 not in ("INL", "INR") else "OFF", SUB2=SUB[min(b(68), 4)], PW2=s.s7(72),
             SPD2=b(77) & 0x7F, PWM2=b(81) & 0x7F, AM2=b(100) & 1,
             NSH=b(91) & 0x7F, NCOL=s.s7(271), NFAD=s.s7(93), NLEV=b(95) & 0x7F,
             SMD=SMD[b(102) & 3], SNC=b(104) & 0x7F, BND=s.s7(107), SLI=b(109) & 0x7F, TRG=b(111) & 1,
             DRFT=24 if b(280) & 1 else 0,
             FRQ=_c(b(120) + b(121) / 256.0, 0, 127), RES=b(123) & 0x7F, OVR=s.s7(125), FTRK=s.s7(127),
             DEP=s.s7(129))
    # 2026-12-20 (Eugene, 011 SEAGULL three octaves high): the A4's keytrack, a switch per oscillator (bytes 52 and 54,
    # kimasendorf's table). Off, the oscillator stays at one pitch: TUN above C1 [Likely: 011's OSC2 at +46 is the
    # demo's strongest peak, MIDI 70]. Ours: KTRK FIX2 (OSC2 at C3) or FIX (both), so TUN 24 lower; OSC1 alone fixed we
    # cannot do (FIX2 fixes OSC2)
    trk1, trk2 = b(52) & 1, b(54) & 1
    if not trk1 or not trk2:
        if not trk1 and trk2:
            lost.append("OSC1 keytrack off (we fix OSC2 only, or both)")
        else:
            p["KTRK"] = "FIX" if not trk1 else "FIX2"
            # (from va, synth-model bb016a4; Eugene, 011: every key the same note) our sync makes the slave take the
            # fixed oscillator's pitch; the A4's demo keeps its melody over the fixed one: sync off here
            if p["SMD"] != "OFF":
                lost.append(f"sync {p['SMD']} with a fixed oscillator (off: ours locks every key to it)")
                p["SMD"] = "OFF"
            for k in (("TUN1", "TUN2") if not trk1 else ("TUN2",)):
                p[k] = _fold(s.s7(43 if k == "TUN1" else 45) - 24)
    for k in ("TUN1", "TUN2"):
        v = s.s7(43 if k == "TUN1" else 45)
        if abs(v) > 60:
            lost.append(f"{k} {v:+d} folded to {p[k]:+d}")
    if s.s7(113) != 0 and b(118):
        lost.append("vibrato fade")
    if b(118) & 0x7F:
        lost.append(f"vibrato (DEP {b(118) & 0x7F})")
    # filter 2 -> the DN2's own filter, its Multimode (TYPE: LP 0, BP 64, HP 127 [Guessing: the morph's ends]);
    # open HP at 0 / LP at 127 is neutral (open LP)
    typ, f2 = min(b(136), 6), b(132) + b(133) / 256.0
    env = s.s7(141)                              # its ENVF depth -> the DN2's ENV (the FLTR page's envelope)
    # 2026-12-20 (Eugene, 038 B ELEKTRO silent): a BS or PK filter passes the whole band but a notch or a bell, so it
    # is ported open (its colour lost); as an LP at its frequency (12 there) it shut the sound
    # 2026-12-20 (Eugene, 003 SKYLAB: the demo subdued, the port shiny): the A4's BS notch is widest at RES 0 (the
    # manual), so a low-resonance BS in the middle of the range takes out a wide band. Approximated as a gentle LP two
    # octaves above the notch [Guessing]; below FREQ 40 (038's 12) it stays open.
    if typ == 5 and (b(134) & 0x7F) < 32 and f2 >= 40:
        f2d = dict(FREQ=_c(f2 + 24, 0, 127), RESO=0, TYPE=0)
        lost.append(f"filter 2 type BS (a wide notch at {f2:.0f}: an LP at {f2d['FREQ']:.0f})")
        env = 0
    elif (typ in (3, 4) and f2 < 1) or (typ in (0, 1) and f2 >= 127) or typ >= 5:
        f2d = dict(FREQ=127, RESO=0, TYPE=0)
        if typ >= 5:
            lost.append(f"filter 2 type {('BS', 'PK')[typ - 5]} (open)")
            env = 0
    else:
        f2d = dict(FREQ=_c(f2, 0, 127), RESO=b(134) & 0x7F, TYPE={0: 0, 1: 0, 2: 64, 3: 127, 4: 127}.get(typ, 0))
    # ENVF's destinations A / B (ours: the ladder's DEP is ENVF's own; F2's frequency the DN2's ENV)
    for nm, dst, dep in (("ENVF A", 198, 207), ("ENVF B", 200, 209)):
        d, v = b(dst), s.depth(dep)
        if d == NONE or abs(v) < 1:
            continue
        if d == 0x27:
            if typ < 5:                          # (an open BS / PK: nothing to move)
                env += v / 2
        elif A4_DST.get(d) == "FRQ":             # 2026-12-20: ENVF to filter 1's frequency: the ladder's DEP (ENVF's)
            p["DEP"] = _c(p["DEP"] + v / 2, -64, 63)
        else:
            lost.append(f"{nm} -> {A4_DST.get(d, A4_NAMES.get(d, hex(d)))} {v:+.0f}")
    f2d["ENV"] = _c(env, -64, 63)
    f2d["KEYT"] = 0
    e2 = [(b(203), s.depth(212)), (b(205), s.depth(214))]
    e2 = [(d, v) for d, v in e2 if d != NONE and abs(v) >= 1]
    # 2026-12-20: one destination only: one we have, the ladder's FRQ first (it may be what opens the sound)
    e2.sort(key=lambda dv: (dv[0] not in A4_DST, A4_DST.get(dv[0]) != "FRQ"))
    if e2:
        d, v = e2[0]
        if d in A4_DST:
            p.update(DST2=A4_DST[d], DEP2=_c(v / 2, -64, 63), ATK2=b(161) & 0x7F, DEC2=b(168) & 0x7F)
            if b(175) & 0x7F:
                lost.append(f"ENV2 sustain {b(175) & 0x7F}")
        else:
            lost.append(f"ENV2 -> {hex(d)}")
        for d, v in e2[1:]:
            lost.append(f"ENV2 B -> {A4_DST.get(d, A4_NAMES.get(d, hex(d)))} {v:+.0f}")
    # the A4's two LFOs (each two destinations) -> the DN2's three (one each): LFO1 A, LFO2 A, then the larger B
    lfos = []
    for k, (shp, mode, sph, fad, spd, mul, routes) in enumerate((
            (239, 235, 230, 225, 216, 221, ((244, 253), (246, 255))),
            (241, 237, 232, 228, 219, 223, ((248, 257), (251, 260))))):
        base = dict(SPD=b(spd) & 0x7F, MULT=b(mul), FADE=s.s7(fad), WAVE=min(b(shp), 6), SPH=b(sph) & 0x7F,
                    MODE=min(b(mode), 4))
        # 2026-12-20 (Eugene, 007 "buzzy"): the A4's MUL has 36 places [Likely: 0..11 x tempo, 12..23 fixed 120 BPM,
        # 24..35 the tuning fork, locked to the oscillator's pitch]. Locked to the note it is audio-rate and harmonic; a
        # DN2 LFO cannot follow the note, and passed through it buzzed. Left out.
        if b(mul) >= 24:
            for j, (dst, dep) in enumerate(routes):
                if b(dst) != NONE and abs(s.depth(dep)) >= 1:
                    lost.append(f"LFO{k + 1} {'AB'[j]} -> {LFO_DST.get(b(dst), hex(b(dst)))} (pitch-locked, MUL {b(mul)})")
            continue
        for j, (dst, dep) in enumerate(routes):
            d, v = b(dst), s.depth(dep)
            if d == NONE or abs(v) < 1:
                continue
            t = LFO_DST.get(d)
            if t is not None and t.startswith("F2") and typ >= 5:   # 2026-12-20: filter 2 ported open: nothing to move
                lost.append(f"LFO{k + 1} {'AB'[j]} -> {t} (filter 2 open)")
                continue
            if t is None:
                lost.append(f"LFO{k + 1} {'AB'[j]} -> {A4_NAMES.get(d, hex(d))} {v:+.0f}")
                continue
            lfos.append(dict(base, DEST=t, DEP=_c(v / 2, -64, 63), _w=abs(v), _n=f"LFO{k + 1} {'AB'[j]}", _a=j == 0))
    lfos.sort(key=lambda l: (not l["_a"], l["_n"] if l["_a"] else "", -l["_w"]))   # A routes LFO1 then LFO2 (an LFO2
    #                                                                     route to LFO1's settings needs LFO1 first)
    for l in lfos[3:]:
        lost.append(f"{l['_n']} -> {l['DEST']} (no fourth LFO)")
    # an A4 LFO2 route to LFO1's settings: the DN2 LFO carrying A4 LFO1 (its first route), and only from a later one
    keep = lfos[:3]
    first1 = next((i for i, l in enumerate(keep) if l["_n"].startswith("LFO1")), None)
    for i, l in enumerate(keep):
        if l["DEST"].startswith("L1"):
            if first1 is None or first1 >= i:
                lost.append(f"{l['_n']} -> LFO1 {l['DEST'][2:]} (no earlier LFO carries A4 LFO1)")
                l["_drop"] = True
            else:
                l["DEST"] = f"L{first1 + 1}{l['DEST'][2:]}"
    lfos = [l for l in keep if not l.get("_drop")]
    lfos = [{k: v for k, v in l.items() if not k.startswith("_")} for l in lfos[:3]]
    amp = tuple(b(a) & 0x7F for a in (164, 171, 177, 184))
    fltr = tuple(b(a) & 0x7F for a in (159, 166, 173, 180))
    sends = dict(CHO=b(145) & 0x7F, DEL=b(148) & 0x7F, REV=b(150) & 0x7F, PAN=s.s7(152), VOL=b(155) & 0x7F)
    return dict(name=s.name, panel=p, amp=amp, fltr=fltr, sends=sends, f2=f2d, lfos=lfos, lost=lost)


# ---- VA4 (2026-12-20): the A4 settings VA lacks, in the approved layout (notes/VA4.md, LAYOUT) ----------------------
# Destinations are stored as the A4's own routing numbers (A4_NAMES; NONE = 0x60): VA4 takes the A4's list, so the
# converter copies them. Depths: the A4's -128..127.99 halved to the DN2's bipolar 0..127 (64 = 0), as port() does.
# Each entry: DN2 record id -> (top byte, bottom byte); LFO3's records only use their top byte.
LAYOUT = {70: ("ENVF DEP A", "ENVF SHP"), 76: ("ENVF DEP B", "ENVF LEN"), 77: ("ENV2 SUS", "ENVF DST A"),
          80: ("ENV2 REL", "ENVF DST B"), 82: ("ENV2 DEP B", "ENV2 SHP"), 95: ("VIB SPD", "ENV2 LEN"),
          96: ("VIB DEP", "ENV2 DST B"), 98: ("VIB FAD", "AMP SHP"),
          17: ("LFO1 DEP B", None), 24: ("LFO2 DEP B", None), 19: ("LFO1 DST B", None), 22: ("LFO2 DST B", None)}
# (2026-12-20: LFO1 DST B on LFO3's FADE (19), not its DEST (20): stock translates a DEST's value on save and load, so
# an A4 routing number there would be lost; LFO3's DEST stays 0, none, so stock's LFO3 moves nothing)


def _bip(v: float) -> int:
    """an A4 depth (-128..127.99) as a bipolar knob byte (64 = 0)"""
    return _c(v / 2, -64, 63) + 64


def values(raw: bytes) -> dict:
    """the A4 settings VA4 adds, by name, as the bytes VA4 stores"""
    s = Sound(raw)
    b = s.byte
    return {
        "ENVF SHP": min(b(187), 11), "ENVF LEN": b(193) & 0x7F,
        "ENVF DST A": b(198) & 0x7F, "ENVF DEP A": _bip(s.depth(207)),
        "ENVF DST B": b(200) & 0x7F, "ENVF DEP B": _bip(s.depth(209)),
        "ENV2 SUS": b(175) & 0x7F, "ENV2 REL": b(182) & 0x7F, "ENV2 SHP": min(b(189), 11), "ENV2 LEN": b(196) & 0x7F,
        "ENV2 DST B": b(205) & 0x7F, "ENV2 DEP B": _bip(s.depth(214)),
        "AMP SHP": min(b(191), 11),
        "VIB SPD": b(116) & 0x7F, "VIB DEP": b(118) & 0x7F, "VIB FAD": b(113) & 0x7F,
        "LFO1 DST B": b(246) & 0x7F, "LFO1 DEP B": _bip(s.depth(255)),
        "LFO2 DST B": b(251) & 0x7F, "LFO2 DEP B": _bip(s.depth(260)),
    }


def words(raw: bytes) -> dict:
    """record id -> the 16-bit word VA4 stores there (top byte << 8 | bottom byte; bottom 0 where unused)"""
    v = values(raw)
    return {rid: v[hi] << 8 | (v[lo] if lo else 0) for rid, (hi, lo) in LAYOUT.items()}


# ---- VA4's port: the VA's port() with the parts VA4 does the A4's way --------------------------------------------
# Filter 2 is the A4's own (TYP 0..6, FRQ, RES, DEP, TRK as stored bytes, VA4's DSP filter reads them); the ladder's DEP is
# the A4's F1 DEP (ENVF's routes are VA4's own settings, not folded into it); ENV2's A route is its first route (B is
# VA4's); LFO1 and LFO2 carry the A4's LFO1 and LFO2 A routes on the DN2's LFOs, their B routes VA4's settings.
CARRIED = ("filter 2 type", "ENVF A", "ENVF B", "ENV2 B", "ENV2 sustain", "vibrato", "LFO1 B", "LFO2 B",
           "no fourth LFO", "no earlier LFO")


def carried(lost: str) -> bool:
    """a port() 'lost' entry that VA4 keeps"""
    return any(lost.startswith(c) or c in lost for c in CARRIED)


def fork_of(raw: bytes) -> tuple[int, int]:
    """t44: the tuning-fork LFO VA4 plays (one a voice: LFO1's if it is one, else LFO2's): (its LFO 0 / 1, its MUL 1..12
    for x1..x2k), or (-1, 0)"""
    b = Sound(raw).byte
    for k, mul in enumerate((221, 223)):
        if 24 <= b(mul) <= 35:
            return k, b(mul) - 23
    return -1, 0


def fork_reaches(name: str | None) -> bool:
    """t44: an A route to the DN2 control NAME (LFO_DST's) is one the DSP's fork can move (layout.fork_tables)"""
    from ..va import presets as P
    from . import layout as X4
    return name is not None and not name.startswith("L1") and X4.fork_tables()[0][P._dest(name)] != X4.FORK_NONE


def lfo_routes(raw: bytes) -> list[dict]:
    """the A4's LFO1 and LFO2 A routes as DN2 LFOs (port()'s units; DEST a name), each with _n 'LFOj A'; a route the DN2's
    LFO cannot reach, or a pitch-locked LFO, is left out (va4_port names it). t44: the tuning fork (fork_of) is in, with
    _fork its MUL (1..12), if its fork can reach its destination"""
    s = Sound(raw)
    b, out = s.byte, []
    fj, fm = fork_of(raw)
    for k, (shp, mode, sph, fad, spd, mul, (dst, dep)) in enumerate((
            (239, 235, 230, 225, 216, 221, (244, 253)), (241, 237, 232, 228, 219, 223, (248, 257)))):
        d, v = b(dst), s.depth(dep)
        if d == NONE or abs(v) < 1 or LFO_DST.get(d) is None or LFO_DST[d].startswith("L1"):
            continue
        if b(mul) >= 24 and (k != fj or not fork_reaches(LFO_DST[d])):
            continue
        out.append(dict(SPD=b(spd) & 0x7F, MULT=b(mul) if b(mul) < 24 else 0, FADE=s.s7(fad), WAVE=min(b(shp), 6),
                        SPH=b(sph) & 0x7F, MODE=min(b(mode), 4), DEST=LFO_DST[d], DEP=_c(v / 2, -64, 63),
                        _n=f"LFO{k + 1} A", **({"_fork": fm} if k == fj else {})))
    return out


def va4_port(raw: bytes) -> dict:
    r = port(raw)
    s = Sound(raw)
    b = s.byte
    r["panel"]["DEP"] = s.s7(129)
    # filter 2's keytrack: the A4's -64..+63 (32 a semitone a note); ours is unipolar (0 none, 32 a semitone a note).
    # 2026-12-21: it was written raw (64, the A4's "none", read as 2 semitones a note: Eugene's faint sounds)
    trk = s.s7(139)
    r["f2"] = dict(TYPE=min(b(136), 6), FREQ=b(132) & 0x7F, RESO=b(134) & 0x7F, ENV=s.s7(141), KEYT=max(0, trk),
                   FRAC=b(133))          # FREQ's fraction /256 (the A4's 2-byte FRQ; the word's fine byte)
    # ENV2 A: its own first route, to a VA destination (DST2's list); else nothing on the VA's ENV2 controls
    for k in ("DST2", "DEP2", "ATK2", "DEC2"):
        r["panel"].pop(k, None)
    d, v = b(203), s.depth(212)
    r["panel"].update(ATK2=b(161) & 0x7F, DEC2=b(168) & 0x7F)
    lost = [x for x in r["lost"] if not carried(x) and not x.startswith("ENV2 ->") and not x.startswith("LFO")]
    if d != NONE and abs(v) >= 1:
        if d in A4_DST:
            r["panel"].update(DST2=A4_DST[d], DEP2=_c(v / 2, -64, 63))
        else:
            lost.append(f"ENV2 A -> {A4_NAMES.get(d, hex(d))}")
    routes = {l["_n"] for l in lfo_routes(raw)}
    fj, _fm = fork_of(raw)
    from . import layout as X4
    for k, (mul, dst, dep, dstb, depb) in enumerate(((221, 244, 253, 246, 255), (223, 248, 257, 251, 260))):
        fork = b(mul) >= 24
        if b(dst) != NONE and abs(s.depth(dep)) >= 1 and f"LFO{k + 1} A" not in routes:
            name = A4_NAMES.get(b(dst), hex(b(dst)))
            why = (f"{name} (a second tuning fork: one a voice)" if fork and k != fj else
                   f"{name} (the tuning fork can't move it)" if fork else name)
            lost.append(f"LFO{k + 1} A -> {why}")
        if fork and b(dstb) != NONE and abs(s.depth(depb)) >= 1 and (k != fj or X4.fork_tables()[1][b(dstb)] == X4.FORK_NONE):
            name = A4_NAMES.get(b(dstb), hex(b(dstb)))
            lost.append(f"LFO{k + 1} B -> {name} (" + ("a second tuning fork: one a voice)" if k != fj else
                                                       "the tuning fork can't move it)"))
    if trk < 0:
        lost.append(f"filter 2 keytrack {trk} (ours: 0 or more; 0)")
    # t48 (Eugene, 027 FLORA: "the release builds into a very high pitch whistle that hurts my ears"): the A4's F1
    # RESONANCE BOOST (sound menu, byte 285; the A4 manual 9.11.2: "increases the amount of resonance from the first
    # filter"), on in 121 of the pack's 128 sounds and in kittito's A4 recordings our ladder was fitted to [Likely: the
    # default]. Off, the A4's ladder resonates less; ours played every sound as boosted. RES x BOOST_OFF_RES then
    # [Guessing: the manual gives no amount; 0.65 takes 027's 99 to 64, where the model's release rise over OSC2's
    # +36 partial is +3 dB, was +7]. Off in 016 023 027 091 100 102 117 (none of Eugene's approved 001..013)
    if not b(285) & 1 and r["panel"]["RES"]:
        r["panel"]["RES"] = _c(r["panel"]["RES"] * BOOST_OFF_RES, 0, 127)
        lost.append(f"F1 resonance boost off: RES {b(123) & 0x7F} played as {r['panel']['RES']} (an estimate)")
    r["lost"] = lost
    return r


BOOST_OFF_RES = 0.65
