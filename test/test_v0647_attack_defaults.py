"""FR-04 source-only tests: real OS record, exact edit extent, fail-closed guards.

No compiler, generator, firmware output, or emulator. Run on the owner's M4.
The firmware integration check is in emu_machine_sweep.py after M4 codegen/build.
"""
from pathlib import Path
import os
import struct

import pytest

from dnfw.waverider.defaults import (
    BASE, AMP_ATTACK_RECORD, AMP_ATTACK_DEFAULT, attack_default_edit,
)


@pytest.fixture
def stock():
    root = Path(__file__).resolve().parents[1]
    path = Path(os.environ.get("DT2_MAIN_IMG", root.parent / "sec111/section_3_MAIN_OS.bin"))
    assert path.is_file(), f"FR-04: required stock MAIN OS is missing: {path}"
    return path.read_bytes()


def test_FR_04_changes_only_the_real_amp_default(stock):
    va, old, new = attack_default_edit(stock)
    changed = bytearray(stock)
    off = va - BASE
    assert changed[off:off + len(old)] == old
    changed[off:off + len(new)] = new
    assert va == AMP_ATTACK_DEFAULT and len(old) == len(new) == 4
    assert changed[:off] == stock[:off] and changed[off + 4:] == stock[off + 4:]
    before = struct.unpack_from(">15I", stock, AMP_ATTACK_RECORD - BASE)
    after = struct.unpack_from(">15I", changed, AMP_ATTACK_RECORD - BASE)
    assert before[6] == 0x0800 and after[6] == 0
    assert before[:6] == after[:6] and before[7:] == after[7:]


@pytest.mark.parametrize("field,value", [(2, 13), (3, 71), (4, 1), (5, 0x3F00), (6, 0)])
def test_FR_04_refuses_wrong_group_slot_range_or_default(stock, field, value):
    wrong = bytearray(stock)
    struct.pack_into(">I", wrong, AMP_ATTACK_RECORD - BASE + field * 4, value)
    with pytest.raises(ValueError, match="FR-04"):
        attack_default_edit(wrong)


def test_FR_04_refuses_wrong_names_and_truncated_source(stock):
    wrong = bytearray(stock)
    pointer = struct.unpack_from(">I", wrong, AMP_ATTACK_RECORD - BASE + 52)[0]
    wrong[pointer - BASE] ^= 1
    with pytest.raises(ValueError, match="FR-04"):
        attack_default_edit(wrong)
    with pytest.raises(ValueError, match="FR-04"):
        attack_default_edit(stock[:AMP_ATTACK_RECORD - BASE + 59])
