"""Write the VA synth's SHARC source, csrc/waverider/sharc/va.asm (ep/va; notes/VA-ON-T18.md).

    python scripts/gen_va_asm.py [--no-resolve]

The program is `dnfw.va.program.program`: the same calls that, run in Python, are the model the SHARC runner
holds the assembled code to (scripts/sharc_waverider_m5.py, step smp). As scripts/gen_smp_asm.py. Assemble it
with `scripts/gen_waverider_sharc.py --assemble`.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from dnfw.va import program as P          # noqa: E402
from dnfw.waverider import dsp            # noqa: E402

OUT = ROOT / "csrc" / "waverider" / "sharc" / "va.asm"


def build() -> str:
    return P.program(P.layout(), dsp.PING_SW)      # entered from the sample machines' tail; on to PING


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-resolve", action="store_true")
    a = ap.parse_args(argv)
    text = build()
    if not a.no_resolve:
        import sharc_resolve_jumps as R  # noqa: PLC0415  (selas)
        with tempfile.TemporaryDirectory() as tmp:
            text, be, offs = R.resolve(text, dsp.VA_SW, pathlib.Path(tmp))
        print(f"resolved at sw {dsp.VA_SW:#x}: {len(offs)} instructions, {len(be)} bytes of {dsp.VA_L2_SPAN}")
    OUT.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
