"""An A4 sound as a VA4 Digitone II sound file (.dn2pst's 364 raw bytes), over an untouched FM Tone sound (the template).

The VA's 40 controls, the FLTR (ENVF) and AMP envelopes, filter 2, the sends and LFO1 / LFO2 (the A4's LFO1 and LFO2,
their A routes) as the va lane's writer puts them (dnfw.va.sound_file, dnfw.va.presets); then VA4's own settings in the
approved layout (dnfw.va4.a4.LAYOUT, notes/VA4.md): a borrowed setting's knob value in the stored word's LOW byte, its
hidden value in the HIGH byte (the "fine" byte, which stock's save, load and copies keep). Every borrowed word is
written whole, so nothing of the template's is left in them. LFO3's DEST stays 0 (none).
"""
from __future__ import annotations

from ..va import machines as VM
from ..va import presets as P
from ..va import sound_file as SF
from . import a4 as A4

# the borrowed slots VA4 writes whole (both bytes), and LFO3's other fields, cleared
LFO3 = tuple(range(17, 25))


def _put(raw: bytearray, slot: int, value: int, hidden: int = 0) -> None:
    assert 0 <= value <= 127 and 0 <= hidden <= 255, (slot, value, hidden)
    lock = SF.LOCK_OF_SLOT[slot]
    raw[0x20 + 2 * lock:0x22 + 2 * lock] = bytes((hidden, value))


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
    for slot, (hi, lo) in A4.LAYOUT.items():
        _put(raw, slot, vals[hi], vals[lo] if lo else 0)
    return bytes(raw), r["lost"]
