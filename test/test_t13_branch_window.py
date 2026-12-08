"""0.648-t13: one branch per 48-bit window (SHARC+ PRM 4-12, 4-14), by each branch's last short word.

The PRM (SC58x-2158x, 4-12): "In order to ensure there is only one branch in the fetch stage, the last short word of
two branches should not fall in one 48-bit window when using VISA mode"; (4-14) "In case of VISA encoding, two
branches (partially or fully) should not come in any 48-bit window." T12 had three pairs whose last short words were
2 apart: a loop's 48-bit `IF NE JUMP` back as a leaf subroutine's last instruction, then its 32-bit return
`JUMP (M14, I12)` (wr_m2_sub_mcfb, the MnM filter's block; wr_m2_sub_mcdb, the MnM delay's block; wr_pk_sub_vo6_copy).
Stock 1.11's own code has none. Prog.emit_subs now writes such a return as one 48-bit instruction (the same
instruction, the same cycles): its last short word 3 after the branch's.

These hold the DSL to that, and every assembled object the build ships (csrc/waverider/sharc/*.json with its .asm)
to the rule. scripts/gate_branch_window.py checks the built image itself.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from dnfw.perc.dsl import Mem, Prog

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHARC = ROOT / "csrc" / "waverider" / "sharc"
# the objects dnfw.waverider.dsp ships (objects(), pvmix_object(), stereo_object())
SHIPPED = ("perc", "smp", "mfx2", "mfx2z", "ping", "pvmix", "stereo", "idle_load", "block_count", "entry_mark")
BRANCH = re.compile(r"\b(JUMP|CALL|RTS|RTI)\b")
WINDOW = 3


def _sub(p: Prog, body) -> list[str]:
    p.call("s", body)
    p.emit_subs()
    return p.lines


def _ret(lines: list[str]) -> tuple[str, str, str]:
    """the return's line and the lines before and after it"""
    k = max(i for i, x in enumerate(lines) if "JUMP (M14, I12);" in x)
    return lines[k - 1].strip(), lines[k].strip(), (lines[k + 1].strip() if k + 1 < len(lines) else "")


def test_a_sub_that_ends_in_a_loop_returns_in_48_bits():
    p = Prog("emit", prefix="tw")
    lines = _sub(p, lambda: p.loop_r(10, 16, lambda: p.stpost(1, 0), one=12))
    before, ret, after = _ret(lines)
    i = max(k for k, x in enumerate(lines) if "JUMP (M14, I12);" in x)
    assert "IF NE JUMP" in lines[i - 2], lines[i - 3:i + 2]           # the loop's branch back, then the return
    assert before == ".NOCOMPRESS;" and ret.startswith("JUMP (M14, I12);") and after == ".COMPRESS;"


def test_a_sub_that_ends_in_a_branch_then_a_label_returns_in_48_bits():
    """a label between them does not separate them in memory"""
    p = Prog("emit", prefix="tw")

    def body():
        p.ld(0, 0x1000)
        p.ifz(0, "NE", lambda: p.loop_r(10, 4, lambda: p.stpost(1, 0), one=12))
    lines = _sub(p, body)
    i = max(k for k, x in enumerate(lines) if "JUMP (M14, I12);" in x)
    last = [x.split("//")[0].strip() for x in lines[:i]
            if x.split("//")[0].strip() and not x.split("//")[0].strip().startswith(".")
            and not x.split("//")[0].strip().endswith(":")][-1]
    if BRANCH.search(last):
        assert lines[i - 1].strip() == ".NOCOMPRESS;" and lines[i + 1].strip() == ".COMPRESS;"
    else:
        assert lines[i - 1].strip() != ".NOCOMPRESS;"


def test_a_sub_that_ends_in_anything_else_returns_as_before():
    p = Prog("emit", prefix="tw")
    lines = _sub(p, lambda: (p.ld(0, 0x1000), p.st(0x1004, 0)))
    before, ret, after = _ret(lines)
    assert ".NOCOMPRESS;" not in lines and ".COMPRESS;" not in lines
    assert ret.startswith("JUMP (M14, I12);")


def test_run_mode_is_untouched():
    """run mode runs the body where it is called and writes no text, as before"""
    m = Mem()
    p = Prog("run", mem=m, prefix="tw")
    p.iconst(0, 7)
    p.st(0x1000, 0)
    p.call("s", lambda: (p.ld(1, 0x1000), p.st(0x1004, 1)))
    p.emit_subs()
    assert p.lines == [] and m.get(0x1004) == 7


def _statements(asm: pathlib.Path) -> list[str]:
    out = []
    for raw in asm.read_text(encoding="utf-8").splitlines():
        line = raw.split("//")[0]
        line = re.sub(r"/\*.*?\*/", "", line).strip()
        while re.match(r"^[A-Za-z_.$][\w.$]*:", line):
            line = re.sub(r"^[A-Za-z_.$][\w.$]*:\s*", "", line, count=1)
        if not line or line.startswith("."):
            continue
        out += [s.strip() for s in line.split(";") if s.strip()]
    return out


@pytest.mark.parametrize("name", SHIPPED)
def test_no_two_branches_share_a_48_bit_window_in_what_ships(name):
    """every shipped object: two branches one after the other (anything else between) end at least 3 short words
    apart. Read from the committed object's instruction offsets and its source's statements."""
    js, asm = SHARC / f"{name}.json", SHARC / f"{name}.asm"
    assert js.is_file() and asm.is_file(), f"{name}: unchecked is not passing"
    d = json.loads(js.read_text(encoding="utf-8"))
    offs = d.get("instruction_offsets")
    assert offs, f"{name}.json has no instruction offsets"
    st = _statements(asm)
    assert len(st) == len(offs), f"{name}: {len(st)} statements, {len(offs)} instructions"
    nbytes = len(bytes.fromhex(d["object_parcels_be"]))
    sizes = [b - a for a, b in zip(offs, offs[1:])] + [nbytes - offs[-1]]
    assert set(sizes) <= {2, 4, 6}, f"{name}: instruction sizes {sorted(set(sizes))}"
    ends = [(i, offs[i] + sizes[i] - 2) for i, s in enumerate(st) if BRANCH.search(s)]
    close = [(st[i], st[j], (b - a) // 2) for (i, a), (j, b) in zip(ends, ends[1:]) if (b - a) // 2 < WINDOW]
    assert not close, f"{name}: {close[:5]}"
