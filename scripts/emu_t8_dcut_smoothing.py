"""Native DCUT smoother regression; run under run_emac_checked.sh.

The oracle is the same native smoother on an adjacent ordinary slot,
centered by 0x8000. This preserves its complete fractional state and rounding.
"""
from pathlib import Path
import hashlib
import random
import struct

SRC, OUT, STATE, VSOUND = 0x80003AF0, 0x800068E4, 0x8000DE60, 0x800052A8
ENTRY = 0x400DB12A
SITES = ((0x400DB12A, 12), (0x400DB1CA, 10))
REGIONS = ((SRC, 0x171C), (OUT, 0x171C), (STATE, 1734 * 4), (VSOUND, 64))


def run_smoothing(m, layout, stock):
    from unicorn import m68k_const as K
    from emulib import bounded
    stock = stock if isinstance(stock, bytes) else Path(stock).read_bytes()
    uc = m.uc
    registers = [getattr(K, f"UC_M68K_REG_{r}{i}") for r in "DA" for i in range(8)]
    saved = [(address, m.read(address, size)) for address, size in REGIONS]
    patched = [(address, m.read(address, size)) for address, size in SITES]
    original = [(address, stock[address - 0x40000400:address - 0x40000400 + size]) for address, size in SITES]
    stack, stop, mode = 0x46A1FE00, 0x46A20400, 0x46A24000
    sound = 0x46A25000
    scratch = [(address, m.read(address, size)) for address, size in ((mode, 16), (sound, 16 * 256))]
    def put16(address, value): m.write(address, struct.pack(">H", value & 0xFFFF))
    def put32(address, value): m.write(address, struct.pack(">I", value & 0xFFFFFFFF))
    def cell(v, s): return 17 + 101 * v + s
    def call(fn, *args):
        before = [uc.reg_read(r) for r in registers]
        pc, sr = m.pc, uc.reg_read(K.UC_M68K_REG_SR)
        m.write(stack, struct.pack(">I", stop) + b"".join(struct.pack(">I", x) for x in args))
        m.write(stop, bytes.fromhex("4e714e71"))
        uc.reg_write(K.UC_M68K_REG_A7, stack)
        uc.reg_write(K.UC_M68K_REG_SR, 0x2500)  # native audio ISR level
        try:
            count = bounded.run(uc, m.m, fn, stop, 50_000_000)
            assert uc.reg_read(K.UC_M68K_REG_PC) == stop, f"native smoother helper {fn:#x} failed to return: pc={uc.reg_read(K.UC_M68K_REG_PC):#x}, count={count}"
            return [uc.reg_read(r) for r in registers] + [uc.reg_read(K.UC_M68K_REG_SR)]
        finally:
            for r, value in zip(registers, before): uc.reg_write(r, value)
            uc.reg_write(K.UC_M68K_REG_PC, pc)
            uc.reg_write(K.UC_M68K_REG_SR, sr)
            m.pc = pc
    def setup_voice(v, filter_type=14):
        m.write(sound + 256*v, bytes(256))
        m.write(sound + 256*v + 0xDF, bytes([filter_type]))
        put32(VSOUND + 4*v, sound + 256*v)
    def seed(v, target, state):
        for slot, bias in ((78, 0), (77, 0x8000)):
            index = cell(v, slot)
            put16(SRC + 2*index, target ^ bias)
            put32(STATE + 4*index, state ^ (bias << 16))
    def values(v, slot, centered=False):
        index = cell(v, slot)
        return [m.word(OUT + 2*index) ^ (0x8000 if centered else 0),
                m.long(STATE + 4*index) ^ (0x80000000 if centered else 0)]
    def run():
        source_before = m.read(SRC, 0x171C)
        got = call(ENTRY, SRC)
        assert got[0] == OUT
        assert m.read(SRC, 0x171C) == source_before, "smoother changed source parameters"
        return got
    old_macsr = None
    report = {"ok": False, "native_entry": ENTRY, "arithmetic_mode": "ColdFire MACSR=0x20",
              "stock_main_sha256": hashlib.sha256(stock).hexdigest(), "trajectories": {},
              "random_full_state_cases": 0, "stock_scope_cases": 0,
              "dcut_other_cells_stock_exact": False}
    try:
        # Enter the exact fractional MAC mode set by the native audio ISR.
        m.write(mode, bytes.fromhex("7620a9034e75a9804e75"))
        old_macsr = call(mode + 6)[0]
        call(mode)
        assert call(mode + 6)[0] & 0x30 == 0x20
        for v in range(16): put32(VSOUND + 4*v, 0)
        setup_voice(0)
        sequence = [0x7F00, 0x8000, 0xC800, 0x1800, 0xFE00, 0]
        for name, targets in (("crossings", sequence + list(reversed(sequence))),
                              ("old_lp", [0, 0x1800, 0x4000, 0x7F00, 0x4000, 0x1800, 0])):
            seed(0, targets[0], targets[0] << 16)
            rows = []
            for target in targets:
                put16(SRC + 2*cell(0, 78), target)
                put16(SRC + 2*cell(0, 77), target ^ 0x8000)
                steps = []
                for _ in range(32):
                    run()
                    actual, expected = values(0, 78), values(0, 77, True)
                    assert actual == expected, (name, target, actual, expected)
                    steps.append(actual)
                rows.append({"target": target, "steps": steps})
            report["trajectories"][name] = rows
        rng = random.Random(78014)
        endpoints = (0, 1, 0x7EFF, 0x7F00, 0x7FFF, 0x8000, 0x8001, 0xFDFF, 0xFE00)
        for v in range(16): setup_voice(v)
        for trial in range(64):
            for v in range(16):
                target = endpoints[(trial + v) % len(endpoints)] if trial < 18 else rng.randrange(0xFE01)
                base = endpoints[(2*trial + v) % len(endpoints)] if trial < 18 else rng.randrange(0xFE00)
                state = (base << 16) + (0 if base == 0xFE00 else rng.randrange(65536))
                seed(v, target, state)
            run()
            for v in range(16):
                assert values(v, 78) == values(v, 77, True), (trial, v, values(v, 78), values(v, 77, True))
                report["random_full_state_cases"] += 1
        # Out-of-scope filters must retain the whole stock memory result and
        # all returned registers/CCR, including ordinary DTIM slots.
        for kind in (0, 8, 10, 12, 13, 255, 14):
            for v in range(16):
                setup_voice(v, kind)
                seed(v, rng.randrange(0x10000), rng.randrange(1 << 32))
            if kind == 14:
                seed(0, 0x8000, 0x7F000000)
            before = [(ad, m.read(ad, size)) for ad, size in REGIONS]
            candidate_regs = run()
            candidate = [m.read(ad, size) for ad, size in REGIONS]
            for ad, data in before: m.write(ad, data)
            m.apply(original); m.flush()
            native_regs = run()
            native = [m.read(ad, size) for ad, size in REGIONS]
            m.apply(patched); m.flush()
            if kind == 14:
                permitted = {STATE + 4*cell(v, 78) + b for v in range(16) for b in range(4)}
                permitted |= {OUT + 2*cell(v, 78) + b for v in range(16) for b in range(2)}
                assert candidate != native, "scope control did not exercise unsigned correction"
                for (address, _), left, right in zip(REGIONS, candidate, native):
                    assert all(x == y or address+i in permitted for i, (x, y) in enumerate(zip(left, right))), "DCUT changed another cell, including DTIM"
                assert candidate_regs[:16] == native_regs[:16], "active correction changed native data/address registers"
                report["dcut_other_cells_stock_exact"] = True
            else:
                assert candidate == native, (kind, "other-filter memory differs")
                assert candidate_regs == native_regs, (kind, "native register/CCR contract differs", candidate_regs, native_regs)
                report["stock_scope_cases"] += 1
        assert call(mode + 6)[0] & 0x30 == 0x20
        report["ok"] = True
        return report
    finally:
        m.apply(patched); m.flush()
        if old_macsr is not None:
            m.write(mode, bytes.fromhex("263c") + struct.pack(">I", old_macsr) + bytes.fromhex("a9034e75"))
            m.flush()
            call(mode)
        for ad, data in saved + scratch: m.write(ad, data)
