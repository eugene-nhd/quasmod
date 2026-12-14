"""Assemble csrc/lp0/lp0_rx.asm (EXPERIMENT, drive lane: link port 0 receiver; not in any build).

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas python3 scripts/lp0_rx.py'

Addresses are stock DN2 1.11's driver and free room in the v0.648-t26 build (dnfw.waverider.dsp).
"""
from __future__ import annotations

import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from dnfw.image import sharc_object  # noqa: E402

SOURCE = ROOT / "csrc" / "lp0" / "lp0_rx.asm"
CODE_LOAD, CODE_SPAN = 0x200E8000, 0x400        # after mfx2e.asm's span, below _check_l2's ceiling
CODE_SW = 0xB80000 + (CODE_LOAD - 0x20000000) // 2
WORDS = 0x401
BUFFER = 0x200FA000                             # the startup's non-cacheable L2 window (to 0x200fdfff)
WORK, WORK_BYTES = 0x200FB100, 0x80             # the driver's own memory
BLOCK = 0x200FB200                              # our words
NAMES = ("HANDLE", "ERROR", "PAGES", "REFUSED", "LAST_TAG", "EVENTS", "LAST_EVENT", "BASE", "FIRST", "LIMIT")
C = {n: BLOCK + 4 * i for i, n in enumerate(NAMES)}
C |= dict(DESC=BLOCK + 0x40, BUFFER=BUFFER, WORK=WORK, WORK_BYTES=WORK_BYTES, WORDS=WORDS,
          OPEN=0x1CAFFB, SET_CALLBACK=0x1CAB60, SUBMIT=0x1CAAA6)


def _expand(labels: dict[str, int]) -> tuple[str, dict[str, int]]:
    """-> (assembler text, {label: the index of the instruction it names})"""
    out, at, k = [], {}, 0
    for line in SOURCE.read_text(encoding="utf-8").splitlines():
        text = line.split("//", 1)[0].rstrip()
        m = re.fullmatch(r"@(\w+):", text.strip())
        if m:
            at[m[1]] = k
            continue
        text = re.sub(r"\{(\w+)\}(?:\+(0x[0-9a-f]+))?", lambda m: hex(C[m[1]] + int(m[2] or "0", 16)), text)
        text = re.sub(r"@(\w+)(-1)?", lambda m: hex(labels.get(m[1], CODE_SW + 0x80) - (1 if m[2] else 0)), text)
        s = text.strip()
        k += bool(s and not s.startswith(".") and not s.endswith(":"))
        out.append(text)
    return "\n".join(out) + "\n", at


def assemble() -> tuple[bytes, dict[str, int]]:
    """-> (the code in memory order, {label: short-word address})"""
    import sharc_waverider_m3 as m3  # noqa: PLC0415
    labels: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for _ in range(4):
            text, at = _expand(labels)
            src = pathlib.Path(tmp) / "lp0_rx.asm"
            src.write_text(text, encoding="utf-8")
            be, offsets = m3._selas(src, pathlib.Path(tmp))
            new = {n: CODE_SW + offsets[i] // 2 for n, i in at.items()}
            if new == labels:
                break
            labels = new
        else:
            raise SystemExit("the labels did not settle")
    if len(be) > CODE_SPAN:
        raise SystemExit(f"{len(be)} bytes do not fit {CODE_SPAN}")
    return sharc_object.load_bytes(be), {"lp0_start": CODE_SW, **labels}


if __name__ == "__main__":
    code, names = assemble()
    print(f"{len(code)} bytes at {CODE_LOAD:#x}")
    for n, a in names.items():
        print(f"  {a:#x} {n}")
