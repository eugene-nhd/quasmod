"""Compiled DCUT modulation destinations, including stock-path register parity.

The native addition/clamp blocks run with the real installed hooks and C ABI.
The modulation amounts are their already-computed native inputs; the tests do
not replace LFO shapes, depth scaling, or controller multiplication.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
from types import SimpleNamespace

OUT, VSOUND = 0x800068e4, 0x800052a8
SITES = {
    "lfo": (0x40137ab8, 0x40137ad2, bytes.fromhex("7356d0816a04")),
    "controller": (0x400db208, 0x400db21e, bytes.fromhex("98854c84d884")),
    "pitchbend": (0x400db2f4, 0x400db30a, bytes.fromhex("9c874c86dc86")),
}


def run_modulation(m, layout, stock):
    from unicorn import m68k_const as K
    from emulib import bounded
    uc = m.uc
    regs = {name: getattr(K, "UC_M68K_REG_"+name) for name in
            [*(f"D{i}" for i in range(8)), *(f"A{i}" for i in range(8)), "PC", "SR"]}
    saved_regs = {name: uc.reg_read(reg) for name, reg in regs.items()}
    saved_sounds = m.read(VSOUND, 64)
    saved_out = m.read(OUT, 3500)
    original_pc = m.pc
    sound = m.alloc(1163)
    m.write(sound, bytes(1163))
    installed = {kind: m.read(start, 6) for kind, (start, _, _) in SITES.items()}
    for kind, (start, _, native) in SITES.items():
        assert stock[start-0x40000400:start-0x40000400+6] == native
        assert installed[kind][:2] == bytes.fromhex("4ef9"), f"{kind}: missing modulation hook"
    cases = parity = high = low = 0
    def put32(address, value):
        m.write(address, struct.pack(">I", value & 0xffffffff))
    def execute(kind, voice, slot, raw, delta, native=False):
        start, stop, old = SITES[kind]
        m.write(start, old if native else installed[kind])
        m.flush()
        base = OUT + 2*(17+101*voice)
        destination = base + 2*slot
        m.write(destination, struct.pack(">H", raw))
        values = {name: 0x11000000 + 0x101*i for i, name in enumerate(regs) if name[0] in "DA"}
        values["A7"] = 0x46a1fe00
        values["SR"] = 0x2000
        if kind == "lfo":
            values.update(D0=delta, D7=slot, A6=destination, A5=voice)
        elif kind == "controller":
            values.update(D3=slot, D4=(raw << 16)-0x40000000, D5=delta, A0=base)
        else:
            values.update(D5=slot, D6=(raw << 16)-0x40000000, D7=delta, A0=base)
        for name, value in values.items():
            uc.reg_write(regs[name], value & 0xffffffff)
        bounded.run(uc, m.m, start, stop, 100_000)
        assert uc.reg_read(regs["PC"]) == stop, (kind, hex(uc.reg_read(regs["PC"])))
        result = {name: uc.reg_read(reg) for name, reg in regs.items()}
        assert result["A7"] == values["A7"], "unbalanced modulation hook stack"
        return m.word(destination), result
    try:
        # All16 sounding voices, contrasting kit-independent sound filters;
        # neighboring/DTIM destinations; positive and negative fractional sums.
        raws = (0, 1, 0x1800, 0x7eff, 0x7f00, 0x7fff, 0x8000, 0x8001, 0xc800, 0xfe00)
        for voice in range(16):
            put32(VSOUND+4*voice, sound)
            for filter_type, slot in ((14,78),(13,78),(14,77),(14,79),(0,78),(14,68)):
                m.write(sound+0xdf, bytes([filter_type]))
                for kind in SITES:
                    deltas = (-0x1000001, -65536, -1, 0, 1, 65536, 0x1000001) if kind != "lfo" else (-512,-1,0,1,512)
                    for raw in raws:
                        for delta in deltas:
                            actual, regs_after = execute(kind,voice,slot,raw,delta)
                            cases += 1
                            if filter_type == 14 and slot == 78:
                                expected = max(0,min(0xfe00, raw+delta if kind == "lfo" else (raw*65536-delta)//65536))
                                assert actual == expected, (kind,voice,raw,delta,actual,expected)
                                high += raw > 0x7fff
                                if raw <= 0x7f00 and expected <= 0x7f00:
                                    old, _ = execute(kind,voice,slot,raw,delta,native=True)
                                    assert actual == old, ("old LP changed",kind,raw,delta,actual,old)
                                    low += 1
                            else:
                                old, old_regs = execute(kind,voice,slot,raw,delta,native=True)
                                assert (actual,regs_after) == (old,old_regs), ("stock path changed",kind,voice,filter_type,slot,raw,delta,actual,old)
                                parity += 1
        # Actual sound lock wins over the current kit/page. Null voice pointers
        # also retain the complete native path instead of dereferencing them.
        for kind in SITES:
            put32(VSOUND+4*7, 0)
            actual, actual_regs = execute(kind,7,78,0xc800,0)
            old, old_regs = execute(kind,7,78,0xc800,0,native=True)
            assert (actual,actual_regs) == (old,old_regs)
            cases += 1; parity += 1
    finally:
        for kind, (start, _, _) in SITES.items():
            m.write(start, installed[kind])
        m.write(VSOUND, saved_sounds)
        m.write(OUT, saved_out)
        for name, value in saved_regs.items():
            uc.reg_write(regs[name], value)
        m.pc = original_pc
        m.flush()
    assert not m.m.faults, m.m.faults
    return {"ok":True, "cases":cases, "stock_register_parity":parity,
            "legacy_lp_cases":low, "high_half_cases":high, "faults":len(m.m.faults)}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("stock","main","snapshot","layout","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    from emu_v0647_locks import prepare
    a.out.mkdir(parents=True,exist_ok=True)
    m,_=prepare(SimpleNamespace(stock=a.stock,main=a.main,snapshot=a.snapshot,png_dir=a.out))
    lay=json.loads(a.layout.read_text()); lay=lay.get("layout",lay)
    report=run_modulation(m,lay,a.stock.read_bytes())
    report["main_sha256"]=hashlib.sha256(a.main.read_bytes()).hexdigest()
    (a.out/"modulation.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report),flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
