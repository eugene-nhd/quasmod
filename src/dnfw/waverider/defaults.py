"""FR-04: new/reset sounds start with AMP ATK zero, saved sounds keep their values.

This edits the stock parameter record's default, not the sound or frame data.
The record is shared by all audio machine types and all sixteen track slots.
"""
from __future__ import annotations

import struct

BASE = 0x40000400
AMP_ATTACK_RECORD = 0x401F8E14             # record 61 (entry id 62), parameter slot 81
AMP_ATTACK_DEFAULT = AMP_ATTACK_RECORD + 24
AMP_ATTACK_STOCK = 0x00000800


def attack_default_edit(content: bytes | bytearray) -> tuple[int, bytes, bytes]:
    """Return one checked (address, old bytes, new bytes) MAIN OS edit.

    No allocation, runtime writes, or project migration. Refuse another record
    layout or an already-modified default instead of silently accepting it.
    """
    off = AMP_ATTACK_RECORD - BASE
    if off < 0 or off + 60 > len(content):
        raise ValueError("FR-04: stock AMP ATK record is missing")
    words = struct.unpack_from(">15I", content, off)
    # group=11 (Amp), slot=81, range=0..127, default=8.00. The same
    # field numbering is documented by dnfw.params.record.
    if words[2:7] != (11, 81, 0, 0x7F00, AMP_ATTACK_STOCK):
        raise ValueError("FR-04: stock AMP ATK record/default does not match OS 1.11")
    for pointer, expected in zip(words[-3:], (b"Attack Time\0", b"Amp\0", b"ATK\0")):
        at = pointer - BASE
        if at < 0 or bytes(content[at:at + len(expected)]) != expected:
            raise ValueError("FR-04: AMP ATK record name does not match OS 1.11")
    return AMP_ATTACK_DEFAULT, struct.pack(">I", AMP_ATTACK_STOCK), bytes(4)
