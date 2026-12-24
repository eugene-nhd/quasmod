"""No add with carry in any SHARC source of ours (moved from test_t17_swave, 2026-12-24, when SWAVE's tests went with
the Monomachine machines)."""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_no_add_with_carry_in_any_of_our_dsp_code():
    """0.648-t17: selas packs Rn = Rx + Ry + CI (and Rn = Rx - Ry + CI - 1) into a 16-bit compute (Type 2c) whose opcode
    7 the manual's Short Compute table (PRM Table 18-2) makes the integer multiply; selmap reads it back as the add, so
    the gate's decode step passes it, and the SHARC runner executes the multiply. None in any SHARC source of ours"""
    found = []
    for f in sorted((ROOT / "csrc" / "waverider" / "sharc").glob("*.asm")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"[+-]\s*CI\b", line.split("//", 1)[0], re.IGNORECASE):
                found.append(f"{f.name}:{n}: {line.strip()}")
    assert not found, found
    from dnfw.perc import dsl
    assert not hasattr(dsl.Prog, "add_carry")
