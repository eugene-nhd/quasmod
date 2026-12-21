"""Write A4 sounds as VA4 Digitone II sound files (.dn2pst) for Elektron Transfer (notes/VA4.md, LAYOUT).

    python scripts/va4_dn2pst.py TEMPLATE.dn2pst OUTDIR A4.syx [A4.syx ...] [--bank N] [--start S]

TEMPLATE: an untouched FM Tone sound exported from the unit. Each A4 sound (a .syx with one or more sound messages, or
an .afsnd) becomes one file; what VA4 cannot play is listed in OUTDIR/lost.txt. Never commit what it writes (the A4
sounds are Elektron's or a pack's).
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT.parent.parent / "synth-model" / "src"))

from dnfw.va import sound_file as SF     # noqa: E402
from dnfw.va4 import a4 as A4            # noqa: E402
from dnfw.va4 import sound_file as S4    # noqa: E402
from vasynth import dn2pst as D          # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("template")
    ap.add_argument("outdir")
    ap.add_argument("sounds", nargs="+")
    ap.add_argument("--bank", type=int, default=0, help="+Drive bank for the slot field (0 = A)")
    ap.add_argument("--start", type=int, default=1, help="the first slot in the bank (1..256)")
    a = ap.parse_args(argv)
    _man, t = D.read(a.template)
    if t["raw"][SF.TYPE_AT:SF.TYPE_AT + 2] != b"\0\0":
        raise SystemExit("the template should be an untouched FM Tone sound")
    out = pathlib.Path(a.outdir)
    out.mkdir(parents=True, exist_ok=True)
    msgs = [m for f in a.sounds for m in A4.messages(f)]
    lost_lines = []
    for n, m in enumerate(msgs):
        raw, lost = S4.sound(m, t["raw"])
        name = A4.Sound(m).name[:SF.NAME_LEN]
        safe = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in name).strip()
        slot = a.bank * 256 + a.start - 1 + n
        path = out / f"{n + 1:03d} {safe}.dn2pst"
        D.write(path, name, raw, slot, flag=t["flag"])
        assert D.read(path)[1]["raw"] == raw
        lost_lines.append(f"{n + 1:03d} {name}: " + ("; ".join(lost) if lost else "-"))
    (out / "lost.txt").write_text("\n".join(lost_lines) + "\n")
    print(f"wrote {len(msgs)} sounds to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
