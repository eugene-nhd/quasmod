"""The fast link's sound-chip side (drive lane, ../../notes/DRIVE-LINK.md "Design: loading samples over the fast link").

CMD_LINK's src word: 1 starts the receiver (csrc/lp0/lp0_rx.asm's lp0_cmd, once a power-on: csrc/sampler/fastload.c's
self-test asks); any other only reports. Every command reports two words in VERIFY's status halves (10, 11 and 12, 13) and its sequence in 14:

    0      pages filed, then pages refused | error events << 16
    1, 2   the driver's last answer (0 good; 0x100: refused, not in a task) | started << 16, then the longest
           page's core cycles
    3      LP0's control | status << 16, its DMA's status
    4      port B's function enables | directions << 16, LP0's control
    5      the first word of the last page received, the last error event
    6      SUM_A, then SUM_B: the running sums over every page filed (lp0_rx.asm), compared by the main chip (fl4)
"""
from __future__ import annotations

PORTB, LP0, LP0_DMA = 0x31004080, 0x30FFE000, 0x30FFF000
CODE_LOAD, SPAN, TAIL = 0x200E8000, 0x800, 0x780
CODE_SW = 0xB80000 + (CODE_LOAD - 0x20000000) // 2
_NAMES = ("STARTED", "HANDLE", "ERROR", "PAGES", "REFUSED", "LAST_TAG", "EVENTS", "LAST_EVENT", "BASE", "FIRST",
          "LIMIT", "CYCLES", "T0", "SUM_A", "SUM_B", "SAVE")                      # SAVE: four words
WORDS = {n: CODE_LOAD + TAIL + 4 * k for k, n in enumerate(_NAMES)}
# a page's first word: TAG_MAGIC << 24 | sectors << 20 | the pool's sector (512 bytes) where it goes
TAG_MAGIC, SECTORS = 0xA5, 0x19000000 // 512                    # the pool: 400 MB
TEST_SECTOR = 398 * 2048                                        # the self-test's page, 398 MB in (dnfw.sampler.machines PROBE_HI is 399)
LOOK, START, STATE, PORT, PINS, TAG, SUMS = range(7)


def command(p, cmd: int, K: dict) -> None:
    """the command at CMD, in dnfw.sampler.program.recorder's new_command"""
    def start():
        ret = p.label("lp0_ret")
        p.lines.append("      R12 = 0x0;".ljust(40) + f"// return address - 1: {ret}. - 1")
        p.e(f"JUMP {CODE_SW:#x};")
        p.place(ret)
    p.ld(2, cmd + 8)
    p.iconst(12, START)
    if not p.run:                             # the model has no link port
        p.if_(2, "EQ", 12, start, kind="i")
    p.iconst(6, 0)
    for w in ("vmode", "vpos", "vend"):       # no VERIFY or SCAN goes on over these words
        p.st(K[w], 6)

    def report(lo, lo2, hi, hi2):
        def words():
            for out, a, b in (("vsum", lo, lo2), ("vsum2", hi, hi2)):
                p.ld(6, a)
                if b is not None:
                    p.iconst(12, 0xFFFF)
                    p.iop(6, 6, "AND", 12)
                    p.ld(7, b)
                    p.lsh(7, 7, 16)
                    p.iop(6, 6, "OR", 7)
                p.st(K[out], 6)
        return words
    W = WORDS
    for op, what in ((LOOK, report(W["PAGES"], None, W["REFUSED"], W["EVENTS"])),
                     (START, report(W["ERROR"], W["STARTED"], W["CYCLES"], None)),
                     (STATE, report(W["ERROR"], W["STARTED"], W["CYCLES"], None)),
                     (PORT, report(LP0, LP0 + 4, LP0_DMA + 0x30, None)),
                     (PINS, report(PORTB, PORTB + 0x18, LP0, None)),
                     (TAG, report(W["LAST_TAG"], None, W["LAST_EVENT"], None)),
                     (SUMS, report(W["SUM_A"], None, W["SUM_B"], None))):
        p.ld(2, cmd + 8)
        p.iconst(12, op)
        p.if_(2, "EQ", 12, what, kind="i")
    p.ld(6, cmd)
    p.st(K["vdone"], 6)
