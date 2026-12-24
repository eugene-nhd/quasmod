"""An A4 sound as a VA4 Digitone II sound file (.dn2pst's 364 raw bytes), over an untouched FM Tone sound (the template).

The VA's 40 controls, the FLTR (ENVF) and AMP envelopes, filter 2, the sends and LFO1 / LFO2 (the A4's LFO1 and LFO2,
their A routes) as the va lane's writer puts them (dnfw.va.sound_file, dnfw.va.presets); then VA4's own settings in the
approved layout (dnfw.va4.a4.LAYOUT, notes/VA4.md): a borrowed setting's knob value in the stored word's LOW byte, its
hidden value in the HIGH byte (the "fine" byte, which stock's save, load and copies keep). Every borrowed word is
written whole, so nothing of the template's is left in them. LFO3's DEST stays 0 (none). 2026-12-24: layout 2 (the six
that were in FX BR, SRR and OVER in LFO3's low bytes, its marker; BR, SRR, OVER 0).
"""
from __future__ import annotations

from ..va import machines as VM
from ..va import presets as P
from ..va import sound_file as SF
from . import a4 as A4
from . import layout as X4

# the borrowed slots VA4 writes whole (both bytes), and LFO3's other fields, cleared
LFO3 = tuple(range(17, 25))


def _put(raw: bytearray, slot: int, value: int, hidden: int = 0) -> None:
    assert 0 <= value <= 127 and 0 <= hidden <= 255, (slot, value, hidden)
    lock = SF.LOCK_OF_SLOT[slot]
    # the stored struct is raw[5:] (its magic at raw[5]) and its words big-endian from stored + 28: lock l's word is
    # raw[0x21 + 2l] (the value) and raw[0x22 + 2l] (the bottom byte). t46: up to t45 the hidden byte went to raw[0x20 + 2l],
    # the bottom byte of lock l - 1's word, so every hidden setting of a converted sound loaded one word off (out/va4/
    # loadalign.py: stock LOAD in the emulator; 004's ENVF > F2FRQ route was lost, filter 2 stayed shut)
    raw[0x21 + 2 * lock:0x23 + 2 * lock] = bytes((value, hidden))


def _lfo(raw: bytearray, j: int, lfo: dict | None) -> None:
    l = lfo or P.LFO_DEFAULTS[j]
    vals = (l["SPD"], P._mult(l["MULT"]), l["FADE"] + 64, P._dest(l["DEST"]), l["WAVE"], l["SPH"], l["MODE"],
            l["DEP"] + 64)
    for f, v in enumerate(vals):
        slot = 8 * j + f + 1
        _put(raw, slot, SF.LOCK_OF_SLOT[v] if f == 3 and v else v)


def sound(msg: bytes, template: bytes, name: str | None = None) -> tuple[bytes, list[str]]:
    """the A4 sound MSG as a VA4 sound over TEMPLATE; and what was left out"""
    r = A4.va4_port(msg)
    raw = bytearray(template)
    nm = (name or r["name"]).encode("ascii", "replace")[:SF.NAME_LEN]
    raw[SF.NAME_AT:SF.NAME_AT + SF.NAME_LEN] = nm + bytes(SF.NAME_LEN - len(nm))
    raw[SF.TYPE_AT:SF.TYPE_AT + 2] = VM.TYPE.to_bytes(2, "big")
    knobs = {c: VM.CHOICES[c].index(v) if isinstance(v, str) else v for c, v in r["panel"].items()}
    for c, v in {**VM.DEFAULTS, **knobs}.items():
        _put(raw, VM.SLOTS[c][1], VM.word_of(c, v) >> 8)
    for rec, v in zip(P.AMP_RECORDS, r["amp"]):
        _put(raw, SF.SLOT_OF_RECORD[rec], v)
    _put(raw, SF.SLOT_OF_RECORD[P.AMP_MODE[0]], P.AMP_MODE[1] >> 8)
    for rec, v in zip(P.FLT_RECORDS, r["fltr"]):            # ENVF's ATK DEC SUS REL: the A4's values (VA4's law is the A4's)
        _put(raw, SF.SLOT_OF_RECORD[rec], v)
    f2 = r["f2"]
    for k, v in (("FREQ", f2["FREQ"]), ("RESO", f2["RESO"]), ("TYPE", f2["TYPE"]), ("ENV", f2["ENV"] + 64),
                 ("KEYT", f2["KEYT"])):
        _put(raw, SF.SLOT_OF_RECORD[P.F2_RECORDS[k]], v, f2.get("FRAC", 0) if k == "FREQ" else 0)
    for k, rec in P.SEND_RECORDS.items():
        _put(raw, SF.SLOT_OF_RECORD[rec], r["sends"][k])
    # LFO1 and LFO2: the A4's own LFO1 and LFO2 (their A routes); their B routes go to VA4's settings below
    a_routes = {l["_n"]: l for l in A4.lfo_routes(msg)}
    for j in range(2):
        _lfo(raw, j, a_routes.get(f"LFO{j + 1} A"))
    for slot in LFO3:
        _put(raw, slot, 0)
    # VA4's own settings
    vals = A4.values(msg)
    fj, fm = A4.fork_of(msg)
    for k in range(2):                           # t44: a second tuning fork (one a voice) moves nothing, B route neither
        if 24 <= msg_byte(msg, (221, 223)[k]) <= 35 and k != fj:
            vals[f"LFO{k + 1} DST B"] = X4.NONE
    for slot, (hi, lo) in A4.LAYOUT.items():     # (2026-12-24: layout 2, the marker under LFO3's MODE)
        _put(raw, slot, vals[hi] if hi else 0, vals[lo] if lo else 0)
    for slot in X4.OLD_BORROWED:                 # FX BR, SRR, OVER: stock's, off (the A4 has none; layout 1's hosts)
        _put(raw, slot, 0)
    # t44: the tuning fork: FORK (LFO1's MULT's low byte), 1..12 LFO1 x1..x2k, 13..24 LFO2. Its LFO's own fields are
    # its A route's (above; without one, the LFO's defaults with SPD WAV SPH MODE FADE the A4's, DEST none)
    if fj >= 0:
        if f"LFO{fj + 1} A" not in a_routes:
            b = A4.Sound(msg).byte
            shp, mode, sph, fad, spd = ((239, 235, 230, 225, 216), (241, 237, 232, 228, 219))[fj]
            s7 = A4.Sound(msg).s7
            _lfo(raw, fj, dict(P.LFO_DEFAULTS[fj], SPD=b(spd) & 0x7F, MULT=0, FADE=s7(fad), WAVE=min(b(shp), 6),
                               SPH=b(sph) & 0x7F, MODE=min(b(mode), 4), DEST=None, DEP=0))
        lock = SF.LOCK_OF_SLOT[X4.FORK_SLOT]
        raw[0x22 + 2 * lock] = fm + 12 * fj            # (its bottom byte: _put)
    return bytes(raw), r["lost"]


def msg_byte(msg: bytes, at: int) -> int:
    return A4.Sound(msg).byte(at)
