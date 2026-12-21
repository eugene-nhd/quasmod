"""Write VA presets as Digitone II sound files (.dn2pst) for Elektron Transfer (notes/VA-ON-T18.md, "Presets on the
+Drive"). Each is TEMPLATE (an untouched sound exported from the unit) with the preset over it (dnfw.va.sound_file).

    DNFW_VA_A4=ports.json python scripts/va_dn2pst.py TEMPLATE.dn2pst OUTDIR [--bank N] [--start S] [--factory]

Only the A4 ports by default (--factory: the 14 factory sounds too). Never commit what it writes from A4 ports
(Elektron's sound packs).
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT.parent.parent / "synth-model" / "src"))

from dnfw.va import presets as P          # noqa: E402
from dnfw.va import sound_file as SF      # noqa: E402
from vasynth import dn2pst as D           # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("template")
    ap.add_argument("outdir")
    ap.add_argument("--bank", type=int, default=0, help="+Drive bank for the slot field (0 = A)")
    ap.add_argument("--start", type=int, default=1, help="the first slot in the bank (1..256), so a set can follow another")
    ap.add_argument("--factory", action="store_true")
    a = ap.parse_args(argv)
    _man, t = D.read(a.template)
    if t["raw"][SF.TYPE_AT:SF.TYPE_AT + 2] != b"\0\0":
        raise SystemExit("the template should be an untouched FM Tone sound")
    out = pathlib.Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    first = 0 if a.factory else len(P.PRESETS) - len(P.A4)
    for n, k in enumerate(range(first, len(P.PRESETS))):
        name = P.PRESETS[k][0][:SF.NAME_LEN]
        raw = SF.sound(k, t["raw"], name)
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in name).strip()
        D.write(out / f"{n + 1:03d} {safe}.dn2pst", name, raw, a.bank * 256 + (a.start - 1 + n) % 256 + 256 * ((a.start - 1 + n) // 256), flag=t["flag"])
        assert D.read(out / f"{n + 1:03d} {safe}.dn2pst")[1]["raw"] == raw
    print(f"wrote {len(P.PRESETS) - first} sounds to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
