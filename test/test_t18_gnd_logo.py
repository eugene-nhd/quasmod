"""0.648-t18 (owner, 2026-12-11 14:03Z: "The GND sin and GND NOIS instruments need the monomachine icons"):
MACHINE SEL shows the Monomachine's logo (msel_logos.h MSEL_MNM, the one the Monomachine effects show in the FLTR
column) for GND-SIN and GND-NOIS (types 22, 23), where T17 drew stock's picture. md_page.c's msel_logo_of gains that
one line; the rest of md_page.c, every logo and every other type's choice are T18's before it (pinned below). The
gate's MACHINE SEL sweep (scripts/emu_machine_sweep.py, MNM_ICON_TYPES) checks the drawn picture pixel for pixel."""
from __future__ import annotations

import hashlib
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
PAGE = ROOT / "csrc" / "waverider" / "md_page.c"
LINE = ("        case 22: case 23: return &msel_logos[MSEL_L_MNM];            "
        "/* 0.648-t18: GND SIN, NOIS, the Monomachine's */\n")
BEFORE = "051d8736523f84146cd267326ca1c9a98d0367e62482de8fce2110be918ef02f"   # msel_logo_of before this change


def _fn(text: str) -> str:
    a = text.index("static const msel_logo_t *msel_logo_of(void *view)")
    return text[a:text.index("\n}\n", a) + 3]


def test_gnd_sin_and_nois_get_the_monomachine_logo():
    fn = _fn(PAGE.read_text())
    assert fn.count(LINE) == 1
    # in the SYN column's switch (col 0), before its default
    sw = fn[fn.index("if (col == 0)"):fn.index("default: return 0;")]
    assert LINE in sw


def test_only_that_line_changed():
    text = PAGE.read_text()
    fn = _fn(text)
    assert hashlib.sha256(fn.replace(LINE, "").encode()).hexdigest() == BEFORE
    # MSEL_L_MNM: GND's line and the FLTR column's Monomachine effects, nowhere else
    assert text.count("MSEL_L_MNM") == 2


def test_types_22_and_23_are_gnd_and_nothing_else_maps_them():
    from dnfw.waverider import coldfire as C
    assert {22, 23} <= set(C.NEW_TYPES) and 22 in C.LIST_NEW and 23 in C.LIST_NEW
    fn = _fn(PAGE.read_text())
    cases = re.findall(r"case (\d+):", fn)
    assert cases.count("22") == 1 and cases.count("23") == 1


def test_the_sweep_checks_it():
    sweep = (ROOT / "scripts" / "emu_machine_sweep.py").read_text()
    assert "MNM_ICON_TYPES = (22, 23)" in sweep
    assert 'row["mnm_icon_ok"]' in sweep and 'and row["mnm_icon_ok"]' in sweep
