"""0.648-t16: the DSP program's upload buffer, 1 MiB -> 2 MiB (MAIN OS's uploader, 0x400cf34c).

MAIN OS pushes section 7 to the SHARC once a power-up (the init task 0x400cec98 calls the uploader 0x400cf34c).
The uploader:
1. mallocs 1 MiB for the stored (packed) section (0x400cf54c), then 1 MiB for the program (0x400cf576);
2. checks the stored length against 1 MiB (0x400cf5ac) and reads section 7 from flash;
3. writes a 0x03 byte and depacks after it (0x400cf5ce; the depack has no bound of its own);
4. checks the length + 1 against 1 MiB (0x400cf5e4): after the depack, so an image over the bound has already run
   past the buffer when it is refused;
5. pushes length + 1 bytes over SPI and frees both buffers (0x400cf654 the program's, 0x400cf666 the stored one's).

malloc (0x4011ffe8) is a buddy allocator over 32 MiB (blocks of 16 bytes x a power of two): any request over 1 MiB
takes a 2 MiB block. free (0x401201ee) takes a block's size from its bitmap (0x445a1e40), never from the block's own
bytes. At the upload 33.4 of 33.5 MB is free, a 2 MiB block among it. In the emulator (T16's room research,
2026-12-09), the program's buffer asked for 2 MiB is the address asked for 1 MiB gets (0x4484abf0, the lower half of
that block), and the free lists after both frees are exactly the as-built run's: every later allocation gets the
address it gets today.

The change, three same-length edits (dnfw.mfx.coldfire makes them):
- the program's request and the depack's check, 0x100000 -> 0x200000;
- the program buffer's free goes through the shim below: it clears the block's upper 1 MiB (what the stock
  uploader never wrote: the program's bytes past 1 MiB), so the block holds afterwards what it held before the
  upload, then jumps to free with the same argument. It clobbers d0 and a0, which free's own call allows.

The stored section's buffer, its check, the depack, the SPI push and the stored buffer's free stay stock's. The new
bound for the program: 2 MiB - 1 (the 0x03 byte); for the stored section still 1 MiB.

Constants only, no Elektron bytes (opcodes and addresses): dnfw.safety reads them to find the bound the build's own
uploader allows; dnfw.mfx.coldfire makes the edits and assembles SHIM_SOURCE, held to SHIM.
"""
from __future__ import annotations

UPLOADER = 0x400CF34C
STORED_REQ = 0x400CF54C         # move.l #0x100000,-(sp): the stored section's buffer (kept)
PROGRAM_REQ = 0x400CF576        # move.l #0x100000,-(sp): the program's buffer -> 0x200000
STORED_CHECK = 0x400CF5AC       # cmpi.l #0x100000,%d0: the stored length (kept)
PROGRAM_CHECK = 0x400CF5E4      # cmpi.l #0x100000,%d2: the program's length + 1, after the depack -> 0x200000
PROGRAM_FREE = 0x400CF652       # move.l %d3,-(sp) ; jsr 0x401201ee: the program's buffer -> jsr the shim
STORED_FREE = 0x400CF664        # move.l %d4,-(sp) ; jsr 0x401201ee: the stored section's buffer (kept)
FREE = 0x401201EE
STOCK_BUFFER = 0x100000
BUFFER = 0x200000


def _l(v: int) -> bytes:
    return (v & 0xFFFFFFFF).to_bytes(4, "big")


# the uploader's six instructions as stock 1.11 has them
STOCK = {
    STORED_REQ: bytes.fromhex("2f3c") + _l(STOCK_BUFFER),
    PROGRAM_REQ: bytes.fromhex("2f3c") + _l(STOCK_BUFFER),
    STORED_CHECK: bytes.fromhex("0c80") + _l(STOCK_BUFFER),
    PROGRAM_CHECK: bytes.fromhex("0c82") + _l(STOCK_BUFFER),
    PROGRAM_FREE: bytes.fromhex("2f034eb9") + _l(FREE),
    STORED_FREE: bytes.fromhex("2f044eb9") + _l(FREE),
}

# the program buffer's free (0x400cf654's jsr, the buffer the argument at 4(sp), the return address at 0(sp)): the
# block's upper 1 MiB cleared, then free with the stack as it was (free returns to the uploader). Only reached with a
# buffer (every path to 0x400cf652 has the second malloc's result non-zero); a zero one is passed on uncleared
SHIM_SOURCE = f"""
dspup_free:
    move.l  %sp@(4),%d0
    beq.s   2f
    movea.l %d0,%a0
    adda.l  #{STOCK_BUFFER:#x},%a0
    move.l  #{(BUFFER - STOCK_BUFFER) // 4:#x},%d0
1:  clr.l   %a0@+
    subq.l  #1,%d0
    bne.s   1b
2:  jmp     {FREE:#010x}
"""
SHIM = bytes.fromhex("202f0004" "6714" "2040" "d1fc00100000" "203c00040000" "4298" "5380" "66fa"
                     "4ef9401201ee")


def changed(shim_at: int) -> dict[int, bytes]:
    """the six instructions as the change leaves them, the shim at SHIM_AT"""
    return {**STOCK,
            PROGRAM_REQ: bytes.fromhex("2f3c") + _l(BUFFER),
            PROGRAM_CHECK: bytes.fromhex("0c82") + _l(BUFFER),
            PROGRAM_FREE: bytes.fromhex("2f034eb9") + _l(shim_at)}


def program_bound(read) -> tuple[int | None, str]:
    """READ(va, n) -> the build's MAIN OS bytes there (b"" where it has none). -> (the most unpacked program bytes
    the build's own uploader takes, what decided it), or (None, why) when the uploader is neither stock's nor this
    change, or the shim is not there exactly"""
    have = {va: bytes(read(va, len(want))) for va, want in STOCK.items()}
    if have == STOCK:
        return STOCK_BUFFER - 1, "stock's uploader, a 1 MiB program buffer"
    target = int.from_bytes(have[PROGRAM_FREE][4:8], "big") if len(have[PROGRAM_FREE]) == 8 else 0
    want = changed(target)
    if have != want:
        diff = ", ".join(f"{va:#010x}" for va in sorted(want) if have[va] != want[va])
        return None, f"the uploader is neither stock's nor the 2 MiB change (differs at {diff})"
    if bytes(read(target, len(SHIM))) != SHIM:
        return None, f"the program buffer's free calls {target:#010x}, which does not hold the clearing shim"
    return BUFFER - 1, f"the 2 MiB program buffer (0.648-t16; its shim at {target:#010x} checked)"
