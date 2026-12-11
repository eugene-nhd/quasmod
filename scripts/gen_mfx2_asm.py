"""Write `csrc/waverider/sharc/mfx2.asm` (v0.636): the Monomachine effects' post-sum track loop,
dnfw.mfx2.program (docs/v0636-mnm-fx-port.md), its branch targets resolved by
scripts/sharc_resolve_jumps.py. The output is committed and is what selas assembles
(scripts/gen_waverider_sharc.py --assemble).

    python scripts/gen_mfx2_asm.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from dnfw.mfx2 import program as P          # noqa: E402
from dnfw.waverider import dsp              # noqa: E402

OUT = ROOT / "csrc" / "waverider" / "sharc" / "mfx2.asm"
OUTZ = ROOT / "csrc" / "waverider" / "sharc" / "mfx2z.asm"      # v0.642: the routed sources zeroed after the sends
OUTE = ROOT / "csrc" / "waverider" / "sharc" / "mfx2e.asm"      # 0.648-t18: MNM DLY's EQ and SRR


def layout() -> P.Layout:
    return P.dsp_layout()


def main() -> int:
    import sharc_resolve_jumps as RJ        # noqa: PLC0415
    text = P.program(layout())
    OUT.write_text(text, encoding="utf-8", newline="\n")
    RJ.main([str(OUT), hex(dsp.MFX2_SW)])
    OUTZ.write_text(P.zero_program(layout()), encoding="utf-8", newline="\n")
    RJ.main([str(OUTZ), hex(dsp.MFX2Z_SW)])
    OUTE.write_text(P.eqs_program(layout()), encoding="utf-8", newline="\n")
    RJ.main([str(OUTE), hex(dsp.MFX2E_SW)])
    print(f"wrote {OUT.relative_to(ROOT)}: {sum(1 for l in text.splitlines() if l.strip() and not l.strip().startswith(('//', '.GLOBAL')) and not l.strip().endswith(':'))} instructions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
