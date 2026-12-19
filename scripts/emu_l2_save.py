"""L2 the DT2's way (drive lane, TEST BUILD ONLY): a recording's save over the second link, both chips as built.

    ./dev 'cd /work/kittito/drive && DNFW_SELAS=/work/tools/sel/selas $EMU_PY scripts/emu_l2_save.py /work/builds/wip/drive-NAME.syx'

REAL, executed: the build's ColdFire code (power-on, the loader, link.c's save path with its L2 hook, l2save.c: its
task's step, its eDMA set-up, its ch14 interrupt routine, stock's IRQ1 handler 0x400cf120 and port B pulse 0x400cf318,
smp_command and smp_status, the SysEx router) and the build's sound-chip program (wr_smp's commands: CMD_L1's ARM through
l1.asm, stock's SPI1 driver and FreeRTOS's xTaskCreate; the PB_00 callback with stock's transfer end and FreeRTOS's
notify; the task's serve with stock's ring hand-over and PA_3 routine), as emu_fastload runs them.
MODELLED: everything emu_fastload models (no RTOS: L2's task step is called each period, as fl9's are); the wires
and both DMA engines: when the ColdFire's task sleeps, a transfer it started (SERQ 14) moves CITER frames between the
ColdFire's buffers (as its TCDs name them) and the sound chip's rings (where they stand), then, if the TCD asks for it,
the interrupt is taken through the vector the ColdFire installed; a pulse on port B bit 4 runs the sound chip's PB_00
callback and then its task's serve (as its scheduler would, once notified); PA_3 flipping takes the ColdFire's IRQ1
through stock's handler. Faults: a wrong bit, no ready edge, a dead link. NOT SHOWN: the wires' speed, the real DMA
engines and their caches, the RTOS's timing, the old way's packets (a window given back is seen as CMD_SEND asked).
"""
from __future__ import annotations

import pathlib
import random
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
import emu_fastload as F  # noqa: E402
import emu_l1 as E  # noqa: E402
import l1_gen as gen  # noqa: E402
from dnfw.sampler import l1probe as L  # noqa: E402
from dnfw.sampler import machines as SM  # noqa: E402
from dnfw.waverider import dsp  # noqa: E402

TCD14, TCD15 = 0xFC0451C0, 0xFC0451E0
SERQ = 0xFC044018
VEC_CH14, ICR22, CIMR = 0x40000158, 0xFC048056, 0xFC04801D
PORTB_SET = 0xEC094019
IRQ1_HANDLER, SLOT = 0x400CF120, 0x42440960
OS_SEM_TAKE = 0x4000141A                       # L2's task waits here for each answer (the DT2's way)
PORTA_TGL = E.PORTA + 0x34


class Link:
    """the wires and both DMA engines, moved on whenever the ColdFire's L2 task sleeps"""
    def __init__(self, r, sw):
        import unicorn as U
        self.r, self.cf, self.sh, self.sw, self.uc = r, r.cf, r.sh, sw, r.cf.uc
        for a in (0xFC03C000, 0xFC044000, 0xFC045000, 0xFC048000, 0xFC090000, 0xEC094000):
            try:
                self.uc.mem_map(a, 0x1000)
            except U.UcError:
                pass
        self.armed = self.pulsed = False
        self.rxk = self.txk = (0, 0)                   # where the sound chip's rings stand: (descriptor 0/1, frame)
        self.dead = self.no_edge = False
        self.flip_at, self.frames, self.in_step = None, 0, False
        self.pulses = self.edges = self.isrs = self.serves = 0
        self.bad_vector = []
        self.uc.hook_add(U.UC_HOOK_MEM_WRITE, self._serq, begin=SERQ, end=SERQ)
        self.uc.hook_add(U.UC_HOOK_MEM_WRITE, self._portb, begin=PORTB_SET, end=PORTB_SET)
        self.uc.hook_add(U.UC_HOOK_CODE, self._sleep, begin=OS_SEM_TAKE, end=OS_SEM_TAKE)
        for a in (self.cf.syms["l2_ch14"] + 0x2A, IRQ1_HANDLER + 0x2A):     # the two handlers' rte
            assert self.uc.mem_read(a, 2) == b"\x4e\x73", f"no rte at {a:#x}"
            self.uc.hook_add(U.UC_HOOK_CODE, self._rte, begin=a, end=a)

    def _rte(self, uc, a, s, d):
        """unicorn stops on rte (an exception inside QEMU, with no handler here): done as the CPU does it"""
        K = self.cf.K
        sp = uc.reg_read(K.UC_M68K_REG_A7)
        fmt, pc = struct.unpack(">II", bytes(uc.mem_read(sp, 8)))
        assert fmt >> 28 == 4, f"frame {fmt:#x}"
        uc.reg_write(K.UC_M68K_REG_SR, fmt & 0xFFFF)
        uc.reg_write(K.UC_M68K_REG_A7, sp + 8)
        uc.reg_write(K.UC_M68K_REG_PC, pc)

    def _serq(self, uc, t, a, s, v, d):
        if v & 0xFF == 14:
            self.armed = True

    def _portb(self, uc, t, a, s, v, d):
        if v & 0xFF == 0x10:
            self.pulsed = True

    def r16(self, a): return struct.unpack(">H", bytes(self.uc.mem_read(a, 2)))[0]
    def r32(self, a): return struct.unpack(">I", bytes(self.uc.mem_read(a, 4)))[0]

    def sh_call(self, sw, steps=400_000):
        new = self.sh.runner.fresh_call(sw, regs={"R12": 0xFFF}, diagnose_unknown=True)
        res = new.run(max_steps=steps)
        if res.halt.reason != "return without followed call":
            raise RuntimeError(f"sound chip {sw:#x}: {res.halt.reason} at {res.halt.pc_sw:#x}: {res.halt.text}")
        self.sh.runner = new

    def ring(self, desc, at):
        """a frame's address in the sound chip's own descriptor loop (two descriptors a direction; the DMA moves on to
        the next when one's count is done), and the position after it"""
        i, k = at
        d = desc + 0x1C * i
        buf, count = self.sh.word(d + 4), self.sh.word(d + 0xC)
        assert self.sh.word(desc + 0x1C * (1 - i)) and count, f"descriptor {d:#x}: no loop or no count"
        nxt = (i, k + 1) if k + 1 < count else (1 - i, 0)
        return buf + 4 * (k >> 1), k & 1, nxt

    def ring_put(self, h):                             # the low half of a word first
        a, half, self.rxk = self.ring(L.DRX, self.rxk)
        w = self.sh.word(a)
        self.sh.poke(a, (w & 0xFFFF0000) | h if half == 0 else (w & 0xFFFF) | h << 16)

    def ring_get(self):
        a, half, self.txk = self.ring(L.DTX, self.txk)
        w = self.sh.word(a)
        return w & 0xFFFF if half == 0 else w >> 16

    def transfer(self):
        """the DSPI1 frames both ways, as the two TCDs and the sound chip's rings say; 1 if ch14 is to interrupt"""
        n, n14 = self.r16(TCD15 + 0x14), self.r16(TCD14 + 0x14)
        assert n == n14 and self.r16(TCD15 + 0x1C) == n and self.r16(TCD14 + 0x1C) == n, (n, n14)
        assert (self.r32(TCD15 + 0x10), self.r16(TCD15 + 4), self.r16(TCD15 + 6), self.r32(TCD15 + 8)) == (0xFC03C034, 0x202, 4, 4)
        assert (self.r32(TCD14), self.r16(TCD14 + 4), self.r16(TCD14 + 0x16), self.r32(TCD14 + 8)) == (0xFC03C03A, 0x101, 2, 2)
        src, dst = self.r32(TCD15), self.r32(TCD14 + 0x10)
        for k in range(n):
            f = self.r32(src + 4 * k)
            assert f >> 16 == (0x0801 if k == n - 1 else 0x8001), f"frame {k} of {n}: {f:#x}"
            self.frames += 1
            if self.dead:
                h = 0xFFFF
            else:
                self.ring_put(f & 0xFFFF)
                h = self.ring_get()
                if self.flip_at is not None and self.frames == self.flip_at:
                    h ^= 0x0400
            self.uc.mem_write(dst + 2 * k, struct.pack(">H", h))
        return self.r16(TCD14 + 0x1E) & 2

    def take(self, handler, vector):
        """an interrupt taken at the sleep's own rts: its frame (format 4, the vector, SR) above the sleep's return"""
        K = self.cf.K
        sp, sr = self.uc.reg_read(K.UC_M68K_REG_A7), self.uc.reg_read(K.UC_M68K_REG_SR)
        self.uc.mem_write(sp - 8, struct.pack(">II", handler, 0x40000000 | vector << 18 | sr))
        self.uc.reg_write(K.UC_M68K_REG_SR, sr & ~0x0700 | 0x2200)    # supervisor, as the CPU takes it (level 2)
        self.uc.reg_write(K.UC_M68K_REG_A7, sp - 8)                     # (its rte puts the task's mode and stack back)

    def _sleep(self, uc, a, s, d):
        if not self.in_step:
            return
        if self.armed:                                 # a transfer the ColdFire started
            self.armed = False
            if self.transfer():
                vec = self.r32(VEC_CH14)
                if vec != self.cf.syms["l2_ch14"] or self.uc.mem_read(ICR22, 1)[0] != 2 or self.uc.mem_read(CIMR, 1)[0] != 22:
                    self.bad_vector.append(vec)
                    return
                self.isrs += 1
                self.take(vec, 86)
            return
        if self.pulsed:                                # port B bit 4: the sound chip's PB_00, then its task
            self.pulsed = False
            self.pulses += 1
            if self.dead:
                return
            notes = self.sh.word(L.WORDS["TASK"]) + 0x50
            before = self.sh.word(notes)
            self.sh_call(self.sw["l1_pb0"])
            if self.sh.word(notes) != before + 1:
                raise RuntimeError("PB_00 did not notify the sound chip's task")
            self.sh.poke(notes, 0)
            self.sh_call(self.sw["serve"])
            self.serves += 1
            self.rxk = self.txk = (0, 0)               # serve puts both rings back at their start
            if self.sh.word(PORTA_TGL) == 8:
                self.sh.poke(PORTA_TGL, 0)
                if not self.no_edge:
                    self.edges += 1
                    self.take(IRQ1_HANDLER, 65)


def main() -> int:
    fails = []

    def check(what, ok, more=""):
        print(("ok    " if ok else "FAIL  ") + what + (f"  ({more})" if more else ""), flush=True)
        if not ok:
            fails.append(what)

    sec3, sec7 = F.sections(pathlib.Path(sys.argv[1]))
    F.DONE = F.rx.assemble()[1]["lp0_done"]                     # as emu_fastload's own main sets it
    r = F.Run(sec3, sec7, F.image())
    check("power-on and loading as before", r.until_loaded() is not None)
    for a in E.mmrs():
        r.sh.poke(a, 0)
    _, sw = gen.assemble()
    link = Link(r, sw)
    sends = []

    import unicorn as U

    def on_command(uc, a, s, d):
        c = struct.unpack(">5I", bytes(uc.mem_read(uc.reg_read(r.cf.K.UC_M68K_REG_A7) + 4, 20)))
        if c[0] == SM.CMD_SEND:
            sends.append(c)
    r.cf.uc.hook_add(U.UC_HOOK_CODE, on_command, begin=r.cf.syms["smp_command"], end=r.cf.syms["smp_command"])

    def period():
        r.period()
        link.in_step = True
        try:
            r.cf.call("smp_l2_step")                            # L2's task, as if the UI task had blocked
        except Exception:
            K, uc = r.cf.K, r.cf.uc
            print(f"stopped at pc {uc.reg_read(K.UC_M68K_REG_PC):#x}, sr {uc.reg_read(K.UC_M68K_REG_SR):#x}, "
                  f"sp {uc.reg_read(K.UC_M68K_REG_A7):#x}; {link.isrs} interrupts, {link.pulses} pulses, {link.edges} edges")
            raise
        link.in_step = False

    def counts():
        rep = r.cf.sysex(F._request(33, bytes([0])))
        m = F._unpack7(rep[6:-1])
        return list(struct.unpack(">20I", m[4:84]))

    rnd = random.Random(7)

    def take(off, frames):
        words = (frames * 2 + 3) // 4
        base = dsp.SMP_POOL_DDR + SM.REC_OFFSET + off
        vals = [rnd.getrandbits(32) for _ in range(words)]
        vals[0] = 0x80007FFF                                    # full scale: no normalising pass
        for j, v in enumerate(vals):
            r.sh.poke(base + 4 * j, v)
        return vals

    def saved(off, vals):
        start = SM.REC_OFFSET + off
        got = b"".join(r.cf.disk.get(F.STORE + 1 + (start + 512 * k) // 512, bytes(512)) for k in range((4 * len(vals) + 511) // 512))
        return got[:4 * len(vals)] == struct.pack(f"<{len(vals)}I", *vals)

    def quiet(most=20_000):
        """until the loader is idle or done, as when a person saves the next take"""
        for _ in range(most):
            if r.cf.get("smp_lstate") in (0, 4):
                return
            period()

    def save(slot, off, frames, most=60_000):
        quiet()
        sends.clear()
        r.cf.call("smp_save_recording", slot, off, frames)
        for n in range(most):
            period()
            if r.cf.get("smp_saved"):
                return r.cf.get("smp_saved"), n
        return 0, most

    frames = 200_000                                            # 400,000 bytes: 7 windows, the last short
    vals = take(0, frames)
    ok, n = save(4, 0, frames)
    c = counts()
    pieces = (400_000 + 2047) // 2048
    check("a 4.2 s take saved over the second link: every byte on the +Drive as the sound chip holds it",
          ok == 1 and saved(0, vals), f"{n} periods, counts {c}")
    check("all 7 windows came over the second link, none the old way, no CMD_SEND; the check on", c[:5] == [1, 1, 7, 0, 0]
          and c[9] == 1 and not sends, f"on, up, in, back, wrong sums: {c[:5]}, check {c[9]}")
    check(f"in 2 KB pieces (the DT2's request 4): {pieces} pieces, each a request, a pulse, a served answer, a ready edge "
          "and two ch14 interrupts through the vector installed (86, level 2, unmasked)",
          c[6] == pieces == link.serves == link.pulses == link.edges and link.isrs == 2 * pieces and not link.bad_vector,
          f"pieces {c[6]}, serves {link.serves}, pulses {link.pulses}, edges {link.edges}, interrupts {link.isrs}, "
          f"bad vector {link.bad_vector}")
    check("the sound chip's own counts: every request served, none refused",
          r.sh.word(L.WORDS["SERVED"]) == pieces and r.sh.word(L.WORDS["BAD"]) == 0,
          f"served {r.sh.word(L.WORDS['SERVED'])}, bad {r.sh.word(L.WORDS['BAD'])}")
    check("no interrupt or IRQ1 slot left set", r.cf.get("l2_cb") == 0 and link.r32(SLOT) == 0)
    check("each piece's time split five ways for the page, all told and the longest",
          all(c[15 + k] <= c[10 + k] for k in range(5)) and c[11] > 0 and c[12] > 0, f"all told {c[10:15]}, longest {c[15:20]}")

    def faulty(slot, off, most=400):
        """a save that is to go the old way: cut once it has asked for it (the old way's packets never come here)"""
        take(off, 40_000)
        quiet()
        sends.clear()
        r.cf.call("smp_save_recording", slot, off, 40_000)
        for n in range(most):
            period()
            if sends:
                break
        r.cf.call("smp_pl_idle", 1)
        for _ in range(8):
            period()
        return list(sends)

    def delta(a, b):
        return [y - x & 0xFFFFFFFF for x, y in zip(a[2:5], b[2:5])] + [b[5]]

    quiet()
    was = r.cf.get("smp_lstate")
    r.cf.put("smp_lstate", 3)                                   # L_VERIFY: the loader busy
    took = r.cf.call("smp_l2_start", 0x40000, 0x1000, 0x46B20000)
    r.cf.put("smp_lstate", was)
    cb = counts()
    check("a window while the loader is busy: declined at once (the old way), not counted as a failure",
          took == 0 and cb[3] == c[3] and cb[1] == 1 and cb[2:4] == c[2:4], f"took {took}, counts {cb}")

    link.flip_at = link.frames + 5000                           # in the first window
    got = faulty(5, 0x100000)
    link.flip_at = None
    c2 = counts()
    check("one wrong bit: that window's sums differ, it goes the old way (CMD_SEND for that window)",
          delta(c, c2) == [0, 1, 1, 6] and len(got) == 1 and got[0][1:3] == ((SM.REC_OFFSET + 0x100000) // 4, 0x4000),
          f"in, back, wrong, why: {delta(c, c2)}, CMD_SEND {got}")

    vals = take(0x180000, 40_000)
    ok, n = save(10, 0x180000, 40_000)
    c3 = counts()
    check("the next take over the second link again, both windows, every byte", ok == 1 and saved(0x180000, vals)
          and delta(c2, c3)[:3] == [2, 0, 0], f"{n} periods, {delta(c2, c3)}")

    # quasmod's copy while the take records (link.c smp_stream_recording, from rec.c each status): its whole 64 KB
    # windows over the second link while the frames after them are still being made, then the rest at the end
    off, frames, step = 0x600000, 200_000, 1000
    base = dsp.SMP_POOL_DDR + SM.REC_OFFSET + off
    for j in range(frames // 2 + 0x4000):
        r.sh.poke(base + 4 * j, 0xDEADBEEF)                     # not made yet
    vals = [rnd.getrandbits(32) for _ in range(frames // 2)]
    vals[0] = 0x80007FFF
    quiet()
    sends.clear()
    made, during = 0, 0
    while made < frames:
        for j in range(made // 2, (made + step) // 2):
            r.sh.poke(base + 4 * j, vals[j])
        made += step
        period()
        r.cf.call("smp_stream_recording", 11, off, made)
    during = counts()[2] - c3[2]
    r.cf.call("smp_save_recording", 11, off, frames)
    for n in range(60_000):
        period()
        if r.cf.get("smp_saved"):
            break
    c3s = counts()
    check("a take copied while it records (quasmod's stream): its whole windows over the second link as they are made, "
          "the rest at its end, every byte, no CMD_SEND", r.cf.get("smp_saved") == 1 and saved(off, vals) and not sends
          and during >= 5 and delta(c3, c3s)[:3] == [7, 0, 0], f"{during} of 7 windows while recording, {delta(c3, c3s)}")
    c3 = c3s

    link.no_edge = True
    waits = r.cf.os_calls.get(OS_SEM_TAKE, 0)
    got = faulty(6, 0x200000)
    link.no_edge = False
    c4 = counts()
    looked = r.cf.os_calls.get(OS_SEM_TAKE, 0) - waits
    check("no ready edge: the piece given up after its 100 ms (each wake with no answer only looks at the time), the "
          "old way asked for", delta(c3, c4) == [0, 1, 0, 3] and len(got) == 1 and looked > 1 and link.r32(SLOT) == 0
          and r.cf.get("l2_cb") == 0 and r.cf.get("p_t0") == 0, f"{delta(c3, c4)}, CMD_SEND {len(got)}, {looked} wakes")

    gives = []                                                  # the UI task's half of the piece's limit
    def on_give(uc, a_, s_, d_):
        gives.append(struct.unpack(">I", bytes(uc.mem_read(uc.reg_read(r.cf.K.UC_M68K_REG_A7) + 4, 4)))[0])
    hook = r.cf.uc.hook_add(U.UC_HOOK_CODE, on_give, begin=0x4000155C, end=0x4000155C)
    now = r.cf.ticks
    for start, want in ((now - 101 * 132_000, True), (now - 50 * 132_000, False)):
        gives.clear()
        r.cf.put("st", 2), r.cf.put("t_state", 1), r.cf.put("t0", now), r.cf.put("p_t0", (start & 0xFFFFFFFF) | 1)
        r.cf.call("smp_l2_poll")
        check(f"a piece {'past' if want else 'within'} its 100 ms: the UI task {'wakes' if want else 'leaves'} the task "
              f"(its answer semaphore)", (gives == [r.cf.syms["psem"]]) == want and r.cf.get("up") == 1, f"gives {gives}")
    r.cf.put("p_t0", 0), r.cf.put("t_state", 0), r.cf.put("st", 0)
    r.cf.uc.hook_del(hook)

    link.dead = True
    got = faulty(7, 0x300000)
    c5 = counts()
    check("a dead link: no answer, the old way asked for", delta(c4, c5) == [0, 1, 0, 3] and len(got) == 1
          and c5[1] == 1, f"{delta(c4, c5)}, up {c5[1]:#x}")
    got = faulty(8, 0x400000)
    c6 = counts()
    check("the third failure in a row: given up until power-off", c6[1] == 0xFFFFFFFF and delta(c5, c6) == [0, 1, 0, 3],
          f"{delta(c5, c6)}, up {c6[1]:#x}")
    frames0 = link.frames
    got = faulty(9, 0x500000, most=20)
    check("after giving up: the old way at once, DSPI1 untouched", len(got) == 1 and counts()[3] == c6[3]
          and link.frames == frames0, f"CMD_SEND {len(got)}")
    link.dead = False

    rep = r.cf.sysex(F._request(33, bytes([1, 0, 0])))
    c7 = counts()
    check("SysEx 33 op 1 turns it and the check off and clears the counts", F._unpack7(rep[6:-1])[3] == 0
          and c7[0] == 0 and c7[2] == 0 and c7[9] == 0, f"{c7}")
    check("SysEx 33: an unknown op refused", F._unpack7(r.cf.sysex(F._request(33, bytes([2])))[6:-1])[3] == 1)
    check("the loaded samples still there, every word", not r.wrong())
    print(f"\n{len(fails)} failed" if fails else "\nall passed")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
