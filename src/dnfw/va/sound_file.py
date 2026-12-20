"""A VA preset as a Digitone II sound (.dn2pst's 364 raw bytes, version 3: what 1.11 SAVE writes; Eugene's export of
ACID BASS, SLOW PAD and an untouched FM Tone, 2026-12-19).

    0x00..0x10  00 00 00 03 00 be ef ba ce 00 00 00 03 00 00 00 00
    0x11..0x1f  the name (15 bytes, zero-padded)
    0x20 + 2 * lock id   u16 BE, the value's coarse byte (0..127) in the low byte
    0xf8        u16 BE machine type

lock id <- the record's slot (dnfw params' id column; docs/lock-id-table.md): slots 25..64 -> +8; 66..99 -> the table;
the LFOs' 24 (slot 8j + f + 1) -> 4f + j + 1 (field f of LFO j, both from 0). An LFO's DEST is stored as the target's
lock id (a slot at run time).
"""

from __future__ import annotations

from . import machines as VM
from . import presets as P

TYPE_AT = 0xF8
NAME_AT, NAME_LEN = 0x11, 15
_SEQ = (66, 67, 68, 69, 70, 71, 72, 73, 74, 79, 76, 77, 75, 80, 81, 82, 83, 84, 85, 88, 86, 87, 89, 90, 91, 92, 94, 93,
        95, 96, 97, 98, 78, 99)
LOCK_OF_SLOT = {**{s: 73 + k for k, s in enumerate(_SEQ)}, **{s: s + 8 for s in range(25, 65)},
                **{8 * j + f + 1: 4 * f + j + 1 for j in range(3) for f in range(8)}}
# record (entry id) -> slot, for the records the presets write (dnfw params, OS 1.11)
SLOT_OF_RECORD = {36: 67, 37: 68, 38: 66, 49: 69, 51: 79, 67: 88, 68: 86, 69: 87,
                  45: 71, 46: 72, 47: 73, 48: 74,             # FLTR ATK DEC SUS REL
                  62: 81, 64: 83, 65: 84, 66: 85, 73: 91,     # AMP ATK DEC SUS REL, MODE
                  **{r: 8 * j + f + 1 for j, recs in enumerate(P.LFO_RECORDS) for f, r in enumerate(recs.values())}}
DEST_RECORDS = {recs["DEST"] for recs in P.LFO_RECORDS}


def _put(raw: bytearray, slot: int, value: int) -> None:
    lock = LOCK_OF_SLOT[slot]
    raw[0x20 + 2 * lock:0x22 + 2 * lock] = bytes((0, value))


def sound(k: int, template: bytes, name: str | None = None) -> bytes:
    """preset K over TEMPLATE (an untouched sound's raw bytes: everything the preset does not set keeps its value)"""
    raw = bytearray(template)
    nm = (name or P.PRESETS[k][0]).encode("ascii")[:NAME_LEN]
    raw[NAME_AT:NAME_AT + NAME_LEN] = nm + bytes(NAME_LEN - len(nm))
    raw[TYPE_AT:TYPE_AT + 2] = VM.TYPE.to_bytes(2, "big")
    w = P.words(k)
    for c in VM.CONTROLS:
        _put(raw, VM.SLOTS[c][1], w[c] >> 8)
    _, _, amp, _ = P.PRESETS[k]
    for r, v in zip(P.AMP_RECORDS, amp):
        _put(raw, SLOT_OF_RECORD[r], v)
    _put(raw, SLOT_OF_RECORD[P.AMP_MODE[0]], P.AMP_MODE[1] >> 8)
    for r, v in zip(P.FLT_RECORDS, P.fltr(k)):
        _put(raw, SLOT_OF_RECORD[r], v)
    for r, v in zip(P.EXTRA_RECORDS, P.extra(k)):
        if r in DEST_RECORDS:
            v = LOCK_OF_SLOT[v] if v else 0
        _put(raw, SLOT_OF_RECORD[r], v)
    return bytes(raw)
