"""The second link's sound-chip side (drive lane, TEST BUILD ONLY: ../../notes/DRIVE-LINK.md "Test L2").

L2 the Digitakt II's way (../../notes/DRIVE-LINK.md "L2 the DT2's way"). CMD_L1: src = op (1 ARM; anything else
only reports), dest = the address of a pair of words to report. ARM opens SPI1, puts the 2 KB rings up and creates
the request task (the DT2's "RPC dispatcher"); from then on the ColdFire asks over the link itself: a 12-byte request
on DSPI1, then a pulse on its port B bit 4 (the sound chip's PB_00), and the task answers 2 KB and flips PA_3.
csrc/l1/l1.asm does the work. Every command reports DM(dest) and DM(dest + 4) in VERIFY's status halves (10, 11 and
12, 13) and its sequence in 14. The ColdFire (csrc/sampler/l2save.c) asks only for the pairs in PEEKS.

Memory (../../notes/DRIVE-LINK.md "Open items 2-4"): code after lp0.asm's span, below _check_l2's ceiling; the
buffers and rings in the startup's non-cacheable L2 window, above the fast link's (which ends at 0x200FB280).
"""
from __future__ import annotations

CMD_L1 = 12
CODE_LOAD, SPAN, TAIL = 0x200E8800, 0x1000, 0xF80
CODE_SW = 0xB80000 + (CODE_LOAD - 0x20000000) // 2
_NAMES = ("OP", "SEED", "COUNT", "SERVED", "BAD", "ERROR", "HANDLE", "ARMED", "CLOSE_RET", "TXA", "RXA", "RXM",
          "TASK", "WOKEN", "REQ", "NAME", "ISAVE", "SAVE")                    # SAVE: nine words
WORDS = {n: CODE_LOAD + TAIL + 4 * k for k, n in enumerate(_NAMES)}
HANDLE_AT = 0x2C0078                        # where stock's SPI1 open puts the handle (SPI1's own word)
TXBUF, RXBUF = 0x200FC000, 0x200FC900       # 2 KB each, and room for an answer's 4-byte sum after it
DTX, DRX, BLOCK = 0x200FD200, 0x200FD240, 0x200FD280
MAXWORDS = 0x200                            # 32-bit words a buffer holds (ARM's rings)
ANSWER = 0x800                              # bytes an answer (the DT2's request 4: 0x800)
SUM_AT = TXBUF + ANSWER                     # the answer's 32-bit sum, sent after its 2 KB (not the DT2's)
ANSWER_IN = ANSWER + 4                      # bytes the ColdFire clocks in for an answer: 1,026 16-bit frames
REQ_SAVE = 4                                # the DT2's request number for reading recorded audio
REQ_BYTES = 12                              # {u16 4, u16 flag, u32 pool byte offset, u32 frames}, big-endian
FRAMES_MAX = ANSWER // 2                    # 16-bit frames an answer
PB0_OFFSET = 3                              # l1.asm's second entry (the PB_00 callback) at CODE_SW + 3
STACK_WORDS, PRIORITY = 1000, 1             # the DT2's request task: 1000, priority 1
SPI1, SPI1_TX_DMA, SPI1_RX_DMA = 0x3102F000, 0x3102D100, 0x3102D180
LOOK, ARM = range(2)
# the pairs the ColdFire asks for (l2save.c), none with a read side effect
PEEKS = (WORDS["SERVED"],                   # 0: SERVED, BAD (the task's counts)
         WORDS["ERROR"])                    # 1: ERROR, HANDLE (after ARM)


def command(p, cmd: int, K: dict) -> None:
    """the command at CMD, in dnfw.sampler.program.recorder's new_command"""
    W = WORDS
    for k, name in ((8, "OP"), (12, "SEED"), (16, "COUNT")):
        p.ld(2, cmd + k)
        p.st(W[name], 2)
    if not p.run:                             # the model has no SPI1
        ret = p.label("l1_ret")
        p.lines.append("      R12 = 0x0;".ljust(40) + f"// return address - 1: {ret}. - 1")
        p.e(f"JUMP {CODE_SW:#x};")
        p.place(ret)
    p.iconst(6, 0)
    for w in ("vmode", "vpos", "vend"):       # no VERIFY or SCAN goes on over these words
        p.st(K[w], 6)
    p.ld(2, cmd + 20)                         # the pair to report (I1 as PREVIEW uses it)
    p.seti(1, 2)
    p.ldi(6, 0, 1)
    p.st(K["vsum"], 6)
    p.ldi(6, 1, 1)
    p.st(K["vsum2"], 6)
    p.ld(6, cmd)
    p.st(K["vdone"], 6)
