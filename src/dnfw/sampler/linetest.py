"""TEST BUILD ONLY (drive lane, ../../notes/DRIVE-LINK.md step 4): the ready-line test's sound-chip command.

CMD_LINE's src word is an operation on PB4, the pin that is LP0_ACK; nothing else is touched:

    0 report    nothing changes; the pin and registers to VERIFY's status halves
    1 low       PB4 a plain output at 0        2 high   at 1
    3 LP on     link port 0 enabled to receive (no DMA, no interrupt request), PB4 the port's
    4 LP off    link port 0 off, PB4 the port's
    5 restore   as the startup leaves them: PB4 the port's, no output, no input enable; LP0 off

Every command then reports: halves 10, 11 = the pins' read-back, the function-enable register; 12, 13 = LP0's
control register, the direction register; 14 = this command's sequence. The read-back is of pins as they
were set by the command BEFORE (a pin set now may not have settled): ask with 0 after each change.
Register offsets: ADI's port unit (Linux defBF60x_base.h, a sibling); +0 and +0x30 are the ones stock uses.
"""
from __future__ import annotations

PORTB, LP0_CTL = 0x31004080, 0x30FFE000
FER, FER_SET, FER_CLR = PORTB, PORTB + 0x04, PORTB + 0x08
DATA, DATA_SET, DATA_CLR = PORTB + 0x0C, PORTB + 0x10, PORTB + 0x14
DIR, DIR_SET, DIR_CLR = PORTB + 0x18, PORTB + 0x1C, PORTB + 0x20
INEN_SET, INEN_CLR = PORTB + 0x28, PORTB + 0x2C
PIN = 1 << 4
REPORT, LOW, HIGH, LP_ON, LP_OFF, RESTORE = range(6)
FER_STOCK = 0x7FD0

RELEASE = ((FER_SET, PIN), (DIR_CLR, PIN), (INEN_CLR, PIN))      # to the link port, then no output of ours
WRITES = {
    LOW: ((LP0_CTL, 0), (DATA_CLR, PIN), (DIR_SET, PIN), (INEN_SET, PIN), (FER_CLR, PIN)),
    HIGH: ((LP0_CTL, 0), (DATA_SET, PIN), (DIR_SET, PIN), (INEN_SET, PIN), (FER_CLR, PIN)),
    LP_ON: (*RELEASE, (LP0_CTL, 1)),
    LP_OFF: (*RELEASE, (LP0_CTL, 0)),
    RESTORE: ((LP0_CTL, 0), *RELEASE),
}


def command(p, cmd: int, K: dict) -> None:
    """the command at CMD, in dnfw.sampler.program.recorder's new_command"""
    for op, writes in WRITES.items():
        def do(writes=writes):
            for addr, value in writes:
                p.iconst(6, value)
                p.st(addr, 6)
        p.ld(2, cmd + 8)
        p.iconst(12, op)
        p.if_(2, "EQ", 12, do, kind="i")
    p.iconst(6, 0)
    p.st(K["vmode"], 6)                       # no VERIFY or SCAN goes on over these words
    p.st(K["vpos"], 6)
    p.st(K["vend"], 6)
    for word, lo, hi in (("vsum", DATA, FER), ("vsum2", LP0_CTL, DIR)):
        p.ld(6, lo)
        p.iconst(12, 0xFFFF)
        p.iop(6, 6, "AND", 12)
        p.ld(7, hi)
        p.lsh(7, 7, 16)
        p.iop(6, 6, "OR", 7)
        p.st(K[word], 6)
    p.ld(6, cmd)
    p.st(K["vdone"], 6)
