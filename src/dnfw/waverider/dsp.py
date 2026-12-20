"""Waverider's DSP half: every edit Milestone 5 makes to section 7 (the SHARC boot
stream), applied from committed artefacts. `docs/waverider-m5-dsp.md` has the
evidence for each.

    section7(stock) -> the modified boot stream
    section7_idle_only(stock) -> stock plus the idle-time stub alone (patch 4), for
                       measuring the stock engine with nothing of Waverider in it
    placements()    -> what goes where, for a report or a mod's extents

**What it does to DN2 1.11's section 7:**

1. **Adds boot blocks** in L1 block 1's free tail, byte `0x2dd600..0x2e7000`
   (Milestone 5c; M5 used L1 block 2, which silenced the instrument --
   `docs/waverider-dsp-silence.md`): `reader_m5.asm` (sw `0x16eb00`),
   `machine5_live.asm` (sw `0x16ed00`), a zeroed state block (save area, counters,
   16 reader blocks), the 129-entry increment table, the wavetable directory, and
   two original 16 x 512 int16 tables. Every payload is zero-padded to the next
   span, so the region is written end to end: each code span has >= 64 bytes of
   zeros (NOPs) after it and no byte of the region is left unwritten.
2. **Enters the type-5 loop**: the two instructions at sw `0x1c9448` (after the
   Swarmer render loop in `sw 0x1c8ef1`) become `JUMP 0x16f600` and a 16-bit NOP.
   `block_count.asm` there counts the block into reply word 2 and jumps to the loop
   at `0x16ed00`, which re-executes the two instructions before it jumps back to
   `0x1c944c`. (Until the block counter, the JUMP went straight to `0x16ed00`.)
3. **Lets a type-5 frame through**: the frame-nibble -> machine-type lookup
   `0x25d748[5]` becomes 5 (stock 0, FM Tone).
4. **Times the idle task** (`idle_load.asm`, sw `0x16f500`): the back edge of
   FreeRTOS's idle loop, `jump (pc,-0x10)` at sw `0xb88abb` in L2, becomes
   `JUMP 0x16f500`; the stub adds the idle task's own cycles to a running total in
   reply word 1 and jumps back to `0xb88aab`. The SHARC's load is then
   1 - idle / elapsed (`docs/sharc-load.md`).

**What it does not do, on purpose:**

- It does **not** raise `min(R2, 4)` at `0x1c294c` (Milestones 3-4 did). Measured:
  that clamp's input is the frame's per-track field at offset `84 + 2t`, not the
  machine type, which reaches the record through the lookup alone.
- It does **not** touch the per-type setup table `0x8052db90`: the dispatch indexes
  it only after `compu(type, 5)`, so type 5 already takes the no-setup arm that
  MIDI's entry `[4]` also points to (`0x1c90d4`).

Every stock byte it replaces is checked first, and every added span is checked to
lie outside every block of the stock stream (loaded or filled). This module is pure:
bytes in, bytes out.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import struct

from ..image import bootstream, sharc_object
from . import live

STOCK_SHA256 = "336e340aa0cdcd34e314cfa44849f709a3134f6bd4cd57dfc7e15702c83115e2"
LOAD_ALIAS = 0x28000000          # boot-stream load address = LOAD_ALIAS + DM byte address
CODE = pathlib.Path(__file__).with_name("sharc_code.json")

# L1 block 1's free tail (DM byte addresses). Block 1 is 0x2c0000..0x2f0000; the
# stock stream's last byte in it is 0x2dd52c, and the startup enables the DM cache,
# which is carved from the top of block 1 (16 KB at size code 0, the size the
# startup writes; see docs/waverider-dsp-silence.md). REGION ends 36 KB below the
# block's top, so it stays clear of a 16 KB or a 32 KB DM cache.
REGION = (0x2DD600, 0x2E7000)                # W5: tables to DDR; W2: + the scanner; PING: + its code, state, tables; SHFT: + state, tables; RESONATOR: + code, scratch, tables
STOCK_BLOCK1_END = 0x2DD52C
DM_CACHE_32K = 0x2E8000                      # the lowest byte a 32 KB DM cache would own
CODE_SPAN = 0x400                            # each code object is padded to this
STATE_DM, STATE_BYTES = 0x2DDE00, 0x380      # save area, PERC's scratch, idle_load's state
# PERC (v0.11, docs/perc.md): machine type 5, in Waverider's former place. Its code is
# too big for L1 (about 26 KB), so it runs from L2, above everything the stock stream
# loads (scripts/sharc_l2_ceiling.py: neither the engine's init nor any stock machine
# touches L2 above the image's end) and well below the startup's non-cacheable window
# 0x200fa000..0x200fdfff; the I-cache (enabled by the startup, docs/waverider-dsp-silence.md)
# serves it. Its voices' state and scratch stay in L1, its tables in DDR.
PERC_L2_LOAD = 0x200C0000
# stereo lane (2026-12-19, owner: reallocate the areas): quasmod's front door is 2 KB (step 3), so its span is 8 KB;
# the sample machines take the room after it (SMP_L2_LOAD), all of it where code has run on units (PERC v0.17..t29)
PERC_L2_SPAN = 0x2000                        # 8 KB (stereo lane, 2026-12-19); before: 152 KB (0.648-t17: GND, SWAVE; 144 KB v0.59..t16, FM+; 140 KB v0.24..v0.58, with P-I; 80 KB v0.17..v0.23)
# 0.648-t17: it ends at 0x200e6000, inside 0x200e4000..0x200ea000, where the sample machines' code ran on units
# v0.59..v0.73, and below _check_l2's ceiling (64 KB under the non-cacheable window)
PERC_SW = 0xB80000 + (PERC_L2_LOAD - 0x20000000) // 2       # 0xbe0000
L2_IMAGE_END = 0x2008823C                    # the stock stream's last L2 byte
L2_NOCACHE = 0x200FA000                      # the startup's non-cacheable L2 window starts here
PERC_SCRATCH_DM = 0x2DDE80                   # 55 words (dnfw.perc.machines.SC_WORDS)
PERC_STATE_DM, PERC_STATE_STRIDE = 0x2DE180, 128             # 16 voices x 32 words
PERC_TABLES_DDR = 0x81216000                 # dnfw.perc.machines.tables_bytes
# the Machinedrum machines (v0.17, docs/md.md): their tables (the sine, which the DSP fills
# itself, then the host's and DSP2's tables, read from the owner's MD firmware at build
# time), and 16 slots x 1 KB of words
MD_TABLES_DDR = 0x82000000
# v0.32: the voices' working state out of DDR into L2 (docs/others-dn2-research.md: on the
# unit a DDR access costs several times its instruction; L2 0x20088400..0x200B0000 is proven
# on units, by complex-ping's mods, and nothing of the stock's touches L2 above its image,
# scripts/sharc_l2_ceiling.py). The Machinedrum's 16 slots x 1 KB (the Monomachine voices
# keep theirs in the same slots), then the Monomachine's shared scratch (and the voice order
# in its tail). The P-I delay lines (128 KB, too big for the room) stay in DDR, at the
# address they always had, now loaded with zeros at power-on too.
MD_STATE_L2 = 0x200A0000
MNM_SCRATCH_L2 = 0x200A4000
MNM_SCRATCH_BYTES = 0x4000
# v0.36: the DPRO tables (DDRW's and DENS's busiest DDR reads, dnfw.mnm.core DP_TABLES: 976
# words), copied here from the Monomachine tables by the Digibank build, once
MNM_DT_L2 = MNM_SCRATCH_L2 + MNM_SCRATCH_BYTES        # 0x200A8000
MNM_DT_BYTES = 0x1000
# v0.37: the main mix, as the master mix call takes it, for the recorder's MAIN (sampler.machines.MAIN_TAP)
MAIN_TAP_L2 = MNM_DT_L2 + MNM_DT_BYTES                 # 0x200A9000
MAIN_TAP_BYTES = 0x200
MD_DELAY_DDR = 0x82200000                    # 16 slots x core.PI_DELAY_STRIDE
# the sample machines (v0.13, docs/sampler.md): code in L2 after PERC's span, voices and
# scratch in L1 (Waverider's former loop room), the sample pool in DDR from 64 MB in
# stereo: the sample program is 27 KB with the L and R render (24 KB held it until v0.73), so it
# moves below PERC, to 0x200b8000 (32 KB), after this fork's stereo state and MFX2Z.
# PERC starts at 0x200c0000; keep 64 KB clear of the stock image as _check_l2
# asks. 0x200e4000..0x200ea000, where it was, is free. ON THE UNIT: the first build with code there.
# stereo lane (2026-12-19): after the front door's 8 KB, 64 KB (pvmix in its last 1 KB); 0x200b8000..0x200c0000,
# where it was, goes to stereo.py's R pass (its data ends at PERC_L2_LOAD); 0x200d2000..0x200e6000 (80 KB) is free
SMP_L2_LOAD = PERC_L2_LOAD + PERC_L2_SPAN    # 0x200c2000 (stereo lane; 0x200b8000 FR-02..1.0-t2; 0x200e4000 v0.59..v0.73)
SMP_L2_SPAN = 0x10000                        # 64 KB (stereo lane; 32 KB FR-02..1.0-t2, 24 KB v0.28..v0.73)
SMP_SW = 0xB80000 + (SMP_L2_LOAD - 0x20000000) // 2          # 0xbe1000 (stereo lane; 0xbdc000 FR-02)
PVMIX_L2_LOAD = SMP_L2_LOAD + SMP_L2_SPAN - 0x400           # v0.25: pvmix.asm (wr_pvmix)
PVMIX_SW = 0xB80000 + (PVMIX_L2_LOAD - 0x20000000) // 2
SMP_STATE_DM, SMP_STATE_STRIDE = 0x2DEF00, 128  # 16 voices x 128 bytes (v0.15)
SMP_SCRATCH_DM = 0x2DF700                    # after 16 x 128 bytes of state (v0.15)
SMP_STAGE_DM = SMP_SCRATCH_DM + 0x100        # the recorder's block (dnfw.sampler.machines.REC_STAGE)
SMP_LINK_DM = SMP_STAGE_DM + 0x80            # the fast link's scratch, then its packet buffer (v0.16)
SMP_POOL_DDR = 0x84000000                    # the pool's directory, then its frames
# v0.18: the DT2 reader's coefficients (dnfw.sampler.program.tables_bytes, from the owner's
# DT2 image) in DDR; each voice's decimator (12 words) in L1, where Waverider's loop was
SMP_TABLES_DDR = 0x81218000
# (stereo lane speed-ups, 2026-12-19: the coefficients were tried in L1 at 0x2e4b00; the emulator caught the
# stock handler writing records over 0x2e5b48..0x2e65e8, so they stay here. The reader's per-block buffers
# use 0x2e4b00.. instead: sampler.program.SMP_FAST_DM.)
SMP_DEC_DM = SMP_LINK_DM + 0x500                        # 16 x 48 bytes, to 0x2e0080 (W2_RND_DM is 0x2e0100)
# W2's random table (dnfw.waverider.live.rnd_table): Waverider is gone (v0.11), but
# RESONATOR, CZ and GRAN read it here
W2_RND_DM = 0x2E0100                                         # 256 float32 in [0, 1)
# (v0.50..v0.634: FLEX's take GAIN, 2 words at 0x2e0080 in the gap the decimators leave before
# W2_RND_DM, loaded as zeros; gone with FLEX. MON, dnfw.sampler.machines.REC_MON, is at 0x2e0088)
# PING (docs/ping.md): its code (entered from machine5_live's tail), 16 x 128 bytes
# of state, a few words of scratch, then its tables (dnfw.ping.live.tables_bytes).
# v0.45: PING removed. Only its code address stays in use (ping.asm, now the shared tail);
# PING_STATE_DM, PING_T_DM and PING_TABLES_DDR are no longer loaded or read by anything
# shipped, and are kept only for the retired generators (gen_ping/gran_asm's helpers).
PING_CODE_DM, PING_CODE_SPAN = 0x2E0500, 0x1800
PING_SW = PING_CODE_DM // 2                                  # 0x170280
PING_STATE_DM = PING_CODE_DM + PING_CODE_SPAN                # 0x2e1d00
PING_T_DM = PING_STATE_DM + 16 * 128                         # 0x2e2500: t, then scratch
# GRAN (v0.10): PING's and SHFT's tables moved to DDR, so GRAN's code takes theirs
# in L1 (0x2e2540, where PING's tables were) and its state SHFT's (0x2e4b00)
PING_TABLES_DDR = 0x81210000
GRAN_CODE_DM = PING_T_DM + 0x40                              # 0x2e2540
GRAN_SW = GRAN_CODE_DM // 2                                  # 0x1712a0
GRAN_SCRATCH_DM = 0x2E3A00                                   # 32 words, after GRAN's code
# SHFT (docs/shft.md): its code is in ping.asm; 16 x 256 bytes of state (zeros, so a
# fill block in the stream); its sine and pow2 tables (dnfw.shft.live) in DDR
SHFT_STATE_DM, SHFT_STATE_STRIDE = 0x2E3B00, 256             # after GRAN's code
SHFT_TABLES_DDR = 0x81212000
# GRAN (docs/gran.md, filter type 8): 16 x 128 bytes of state in L1, its tables and
# 16 ring buffers of 32768 float32 (128 KB a track, zeros: a fill block) in DDR
GRAN_STATE_DM, GRAN_STATE_STRIDE = SHFT_STATE_DM + 16 * SHFT_STATE_STRIDE, 128   # 0x2e4b00
# v0.43: the Monomachine machines' render scratch (dnfw.mnm.core.Layout: the decimator's input,
# SID's phases, the coefficients, the words, DPRO's buffers) out of L2 into L1 after GRAN's state:
# every Monomachine voice reads and writes it all through its block (SID about 7,000 accesses,
# DDRW 6,800, docs/dsp-cost.md), and an L1 access costs no more than its instruction. The
# bookkeeping (keys, costs, the voice order, rests, strikes) stays at MNM_SCRATCH_L2.
MNM_RENDER_DM = 0x2E5400
MNM_RENDER_BYTES = 0x1000                                    # to 0x2e6400 (core.RENDER_BYTES used)
# FR-05: upstream 5085d8a4, shared P-I per-block scratch in proven L1 zero tail.
# No sample-pool or persistent delay-line address changes.
PI_SCRATCH_DM = MNM_RENDER_DM + MNM_RENDER_BYTES             # 0x2e6400
PI_SCRATCH_BYTES = 0x800                                     # to 0x2e6c00
GRAN_TABLES_DDR = 0x81214000
GRAN_BUF_DDR, GRAN_BUF_STRIDE = 0x81400000, 0x20000
# v0.632, the Monomachine effects in the filter slot (dnfw.mfx, docs/mfx.md): their code is
# ping.asm's track loop (PING's place); 16 x 256 bytes of state where SHFT's was, a few words of
# scratch and MIX 0's block where PING's loop counter was (all zeros: ping.asm's padding loads
# them), and a delay line a track where GRAN's ring buffers were (cleared by the code itself
# when an effect starts on a track, so nothing is loaded there)
MFX_STATE_DM, MFX_STATE_STRIDE = SHFT_STATE_DM, 256          # 0x2e3b00
MFX_SCRATCH_DM = PING_T_DM                                   # 0x2e2500: the words, then 32 floats at +0x40
MFX_BUF_DDR, MFX_BUF_STRIDE = GRAN_BUF_DDR, GRAN_BUF_STRIDE
# v0.636, the Monomachine effects ported from its DSP, post-sum (dnfw.mfx2, docs/v0636-mnm-fx-port.md):
# code in L2 at MFX2_L2_LOAD (in the room the units have proven, below PERC's code), entered by a
# JUMP at sw 0x1C2557; its scratch and 16 x 256 bytes of state in L1 in GRAN's old code room
# (0x2e2540..0x2e3a00, not assembled since GRAN went); its tables in DDR where PING's were; its lines
# where the v0.632 effects' were (the old loop keeps only RING MOD, which has none)
# v0.647: 26,492 assembled bytes exceed the former 24 KiB span. Start in
# the existing free L2 gap after the recorder tap (0x200a9000..0x200a9200).
MFX2_L2_LOAD = 0x200A9400
MFX2_SW = 0xB80000 + (MFX2_L2_LOAD - 0x20000000) // 2
MFX2_SCRATCH_DM = 0x2E2600
MFX2_STATE_DM = 0x2E2900
MFX2_BUF_DDR = MFX_BUF_DDR
# v0.638: the site moved from sw 0x1C2557 (on TRACK_BUF, Overbridge's per-track buffer, after the main mix)
# to sw 0x1C304F, in the per-block function between the voices' call (whose scatter writes each voice's
# stereo lanes) and the mixer's (dnfw.mfx2.program)
MFX2_SITE_SW = 0x1C304F                      # `R4 = PASS R1, R8 = DM(-31, I6);` (48 bits)
MFX2_SITE_STOCK_LINE = "R4 = PASS R1, R8 = DM(-31, I6);"
# v0.642: a routed track keeps its own sends (dnfw.mfx2.program.zero_program): wr_m2_zero, entered by a JUMP
# that replaces the first instruction of stock's per-track routing (sw 0x1C1F1E, `I7 = modify(I7, -16)` (NW),
# 48 bits; the routing is called only from 0x1c305d, after the FX sends' call at 0x1c3054), zeroes the routed
# sources' lanes there, runs that instruction and jumps back to the routing's second. Its code in L2 right
# after mfx2.asm's span (MFX2Z_L2_LOAD, below)
MFX2Z_SITE_SW = 0x1C1F1E
MFX2Z_SITE_STOCK_LINE = "MODIFY(I7, -16) (NW);"
# v0.640: the effects' tables leave section 7 (the DSP program was within 95 bytes of the 1 MiB upload
# buffer; v0.640's per-track loop is 4 KB more): they travel with the Machinedrum's in the table chunk
# the ColdFire sends at power-on (csrc/sampler/link.c K_TABLES; dnfw.mods.waverider._tables), after
# its tables in the pool's table area, and the effects run once the chunk's READY word holds TABLE_MAGIC
from ..md import core as _mdc                                        # noqa: E402
from ..sampler import machines as _smm                               # noqa: E402
EFX_TABLES_OFF = (_mdc.TABLE_LAYOUT["_end"][0] - _mdc.TABLE_LAYOUT[_mdc.SHIPPED][0] + 0xFFF) & ~0xFFF
MFX2_TABLES_DDR = SMP_POOL_DDR + _smm.TABLE_AREA + EFX_TABLES_OFF    # CHORUS's LP, REVERB's (3.75 KB)
MC_TABLES_DDR = MFX2_TABLES_DDR + 0x1000                             # MNM FILT / DLY's (6.5 KB)
DX_TABLES_DDR = MFX2_TABLES_DDR + 0x3000                             # 0.648-t16: DYNAMIX's (2 KB)
# 0.648-t17: SWAVE's (dnfw.mnm.rom.swave_words, 16.6 KB; sw_tables_bytes) after DYNAMIX's, in the same chunk. In the
# Machinedrum/Monomachine zpack they took the shipped tables past a 4 KB step: EFX_TABLES_OFF, and with it every
# effect's table address in mfx2.asm, would have moved. Here nothing before them moves
SW_TABLES_DDR = MFX2_TABLES_DDR + 0x4000
# 0.648-t18: MNM DLY's EQ and SRR (dnfw.mfx2.mnmeqsrr.tables, at 48 kHz: 12.4 KB) after SWAVE's (which end at
# + 0x8260), in the same chunk; nothing before them moves (eqs_tables_bytes)
EQS_TABLES_DDR = MFX2_TABLES_DDR + 0x9000
MFX2_READY_DDR = SMP_POOL_DDR + _smm.TABLE_READY
MFX2_ROUTES_DDR = SMP_POOL_DDR + 0xF40                               # the route record (dnfw.mfx2.program)
MFX2_TRACKS_DM = 0x2E3900                    # v0.640: the tracks' words (512 B; zeros: ping.asm's padding)
# v0.640: the per-block words (dnfw.mfx2.program X_NAMES, 63 words) in PING's old state room (2 KB, zeros
# in ping.asm's padding, read by nothing since v0.45). They first sat at 0x2e2780, under REVERB's 48-word
# output array (its scratch runs to 0x2e2838): every REVERB block zeroed the track loop's counter and the
# loop ran on past track 16 (the SHARC runner's mfx2 step, 2026-11-25). Layout now refuses an overlap
MFX2_MISC_DM = PING_STATE_DM                 # 0x2e1d00
MFX2_L2_SPAN = 0x6C00                        # ends at the unchanged route-zero entry, 0x200b0000
MFX2Z_L2_LOAD = MFX2_L2_LOAD + MFX2_L2_SPAN   # v0.642: mfx2z.asm (wr_m2_zero), 0x200b0000
MFX2Z_L2_SPAN = 0x400
MFX2Z_SW = 0xB80000 + (MFX2Z_L2_LOAD - 0x20000000) // 2       # 0xbd8000
# 0.648-t18: mfx2e.asm (wr_m2e_eqs, MNM DLY's EQ and SRR: dnfw.mfx2.program.eqs_program), a leaf subroutine of
# mfx2.asm's (whose span had 1,182 bytes left), right after PERC's span: in 0x200e4000..0x200ea000, where the sample
# machines' code ran on units v0.59..v0.73, below _check_l2's ceiling
# ep/va: the VA synth (type 18, dnfw.va.program, va.asm), a program of its own as De-Pattern's FASCIA was
# (54e78434): smp.asm's tail jumps to it, it jumps on to the shared tail at PING_SW. quasmod: its code in the free
# 80 KB after the sample machines' span (0x200d2000..0x200e6000, above); its 16 slots' state in the free L2 below the
# Machinedrum's old state (where FASCIA's voices 0..7 were); the block's scratch in L1, P-I's (they are out) and on to
# REGION's end (ping.asm's zeros)
VA_L2_LOAD = SMP_L2_LOAD + SMP_L2_SPAN         # 0x200d2000
VA_L2_SPAN = 0xA000                            # 40 KB, to 0x200dc000
VA_SW = 0xB80000 + (VA_L2_LOAD - 0x20000000) // 2
VA_STATE_L2 = 0x20098400                       # 16 x 512 bytes, then the guard's cost words and the loop's index
VA_STATE_BYTES = 0x2080
VA_SCRATCH_DM = PI_SCRATCH_DM                  # 0x2e6400: the P-I machines' (out in quasmod) and on to REGION's end
assert VA_L2_LOAD + VA_L2_SPAN <= 0x200E6000
MFX2E_L2_LOAD = 0x200E6000                   # (quasmod step 4: the effects are out; kept as it was, not emitted)
MFX2E_L2_SPAN = 0x1000
MFX2E_SW = 0xB80000 + (MFX2E_L2_LOAD - 0x20000000) // 2       # 0xbf3000
# lp0.asm (lp0_cmd, the fast link's receiver: csrc/lp0, dnfw.sampler.fastlink); its words in the
# span's tail, zeros at every power-on
LP0_L2_LOAD, LP0_L2_SPAN = 0x200E8000, 0x800
LP0_SW = 0xB80000 + (LP0_L2_LOAD - 0x20000000) // 2          # 0xbf4000
# the second link (drive lane): l1.asm (l1_cmd, its request task: csrc/l1, dnfw.sampler.l1probe), after lp0's span
L1_L2_LOAD, L1_L2_SPAN = 0x200E8800, 0x1000                 # 4 KB
L1_SW = 0xB80000 + (L1_L2_LOAD - 0x20000000) // 2            # 0xbf4400
# the second link: the PB_00 pin callback (stock, called with SPI1's handle at 0x2c0078 never set by stock) JUMPs
# to l1.asm's second entry, the DT2's 0x1c7f16 (end the transfer, wake the request task)
PB0_SITE_SW = 0x1CA6A7
PB0_SITE_STOCK = bytes.fromhex("04102c007800")              # R4 = DM(0x2c0078), loader byte order
PB0_SW = L1_SW + 3
# v0.26: RESONATOR and CZ are gone (their types are the Monomachine machines', in PERC's
# voice: docs/mnm.md); their L1 code and scratch are zeros, their DDR the Monomachine's:
# its scratch (the decimator's buffers), then 16 slots' own state, 2 KB each

# its tables (from the owner's Monomachine OS) are decoded with the Machinedrum's, after
# the sine (dnfw.md.core.TABLE_LAYOUT["mnm"]), from what the ColdFire sends at power-on

DDR_FLOOR = 0x80600000                       # nothing of ours below this in DDR

# ep/stretch: SMEAR (De-Pattern's RIFT v0.16..v0.30 machine, type 14 here; dnfw.smear, docs/smear.md):
# smear.asm between smp.asm and the shared tail (ping.asm). Its code in the room the Monomachine effects
# left (mfx2.asm's, 0x200a9400..0x200b0000: L2 proven on units, quasmod 1.0 loads nothing there); its
# voice's words, the stage's words and the mailboxes in the Machinedrum voices' former L2 (as RIFT's);
# its tables, states and (unused: the FFT vocoder is off) lanes in DDR where the Machinedrum's tables
# were. Its tables are in the image (RIFT sends them over the link: its DSP image had no room)
SMEAR_L2_LOAD = 0x200A9400
SMEAR_L2_SPAN = 0x6C00                       # 27 KB, to 0x200b0000 (stereo.asm's code from 0x200b0400)
SMEAR_SW = 0xB80000 + (SMEAR_L2_LOAD - 0x20000000) // 2
SMEAR_VB_L2 = 0x200A0000                     # program.VLayout (9.2 KB)
SMEAR_SCR_L2 = 0x200A2800                    # the stage's words (64 B; zeros: the power-on flag)
SMEAR_MBOX = 0x200A3000                      # 16 mailboxes x 128 B, then the guard's 16 cost words
SMEAR_DDR = 0x82000000                       # (the Machinedrum's tables until quasmod 1.0)
SMEAR_TABLES_DDR = SMEAR_DDR                 # WIN and the transform's tables (VOC only: not computed)
SMEAR_STATE_DDR = SMEAR_DDR + 0x14000        # 16 x 512 B
SMEAR_LANE0_DDR = SMEAR_DDR + 0x18000        # P, RING (16,392 B each lane; VOC only)
SMEAR_LANE1_DDR = SMEAR_DDR + 0x1C800
SMEAR_LANE1_W = SMEAR_DDR + 0x21000          # lane 1's WF, WB (16 KB)
SMEAR_LANE0_W = SMEAR_DDR + 0x25000          # lane 0's (RIFT: in L2)
SMEAR_VTABLES_DDR = SMEAR_DDR + 0x2A000      # the voice's tables and grain windows (the image)
SMEAR_QSIN_DDR = SMEAR_DDR + 0x2C000         # the quarter sine (the image)
SMEAR_PAIRS_DDR = SMEAR_DDR + 0x2D000        # the transform's swap pairs (the image)
SMEAR_DDR_END = SMEAR_DDR + 0x30000
# ep/stretch: TSTRETCH (type 15; csrc/tstretch, heavylight's keyframe engine, AGPL-3.0; notes/STRETCH.md): its object
# (scripts/build_tstretch.py, selcc) in three pieces, where quasmod (1.0-t7: the sample machines' 64 KB, the VA)
# leaves room, all in L2 proven on units: the code from TST_SW (entered from smp.asm by tst_entry) in the free
# 48 KB after the VA's span (0x200dc000..0x200e8000, where PERC's span ran v0.59..0.648); the detector's code
# (tkeo.c) in SMEAR's span after smear.asm (the Monomachine effects' former room); the data (the mailbox, 16
# engines' state and buffers, the bridge's save area and stack) after the VA's slots, below the Machinedrum's
# former state. In DDR, after SMEAR's: 16 keyframe rings (8 KB each), the slots' transient cuts, the detector
TST_L2_LOAD = 0x200DC000
TST_CODE_SPAN = 0xC000                       # 48 KB, to LP0's span (0x200e8000)
TST_SW = 0xB80000 + (TST_L2_LOAD - 0x20000000) // 2          # 0xbee000
TST_DETC_L2 = SMEAR_L2_LOAD + 0x2000         # 0x200ab400: 8 KB for smear.asm first
TST_DETC_SPAN = SMEAR_L2_LOAD + SMEAR_L2_SPAN - TST_DETC_L2  # 19 KB, to 0x200b0000
TST_DATA_L2 = 0x2009A800                     # after VA_STATE_L2's 0x2080 bytes
TST_DATA_SPAN = 0x200A0000 - TST_DATA_L2     # 22 KB, to SMEAR_VB_L2
assert VA_L2_LOAD + VA_L2_SPAN <= TST_L2_LOAD and TST_L2_LOAD + TST_CODE_SPAN <= LP0_L2_LOAD
assert VA_STATE_L2 + VA_STATE_BYTES <= TST_DATA_L2
TST_DDR = 0x82040000
TST_RINGS_DDR = TST_DDR                      # 16 x 2048 words
TST_CUTS_DDR = TST_DDR + 0x20000             # 128 slots x 272 B
TST_DET_DDR = TST_DDR + 0x30000              # tk_state (8.3 KB)
TST_DETEV_DDR = TST_DDR + 0x34000            # 2048 events x 12 B
TST_DETSCR_DDR = TST_DDR + 0x3A000           # 2048 words
TST_DDR_END = TST_DDR + 0x3C000
IDLE_DM = 0x2DEA00                           # idle_load.asm
IDLE_SW = IDLE_DM // 2                       # 0x16f500
IDLE_STATE_DM = 0x2DE100                     # its save area and counters (state block tail)
COUNT_DM = 0x2DEC00                          # block_count.asm, after idle_load.asm
COUNT_SW = COUNT_DM // 2                     # 0x16f600: the entry JUMP's target, which goes on to PERC
EMARK_DM = 0x2DED00                          # entry_mark.asm: EMUCLK as the handler calls 0x1c2712
EMARK_SW = EMARK_DM // 2                     # 0x16f680
OUTPUT_MARK_SW = EMARK_SW + 17               # second routine in entry_mark.asm, after 34 bytes
OUTPUT_SITE_SW = 0x1C9FDB                    # returned from writing the completed SPORT page
OUTPUT_STOCK = bytes.fromhex("871500000200") # stock MODIFY(I7, 2) (NW), loader byte order
L2_LOAD, L2_SW = 0x20000000, 0xB80000        # L2 code: load address 0x20000000 is sw 0xb80000

# stock sites
ENTRY_SW = 0x1C9448                          # i5=dm(-0x18,i6); r10=dm(-0x22,i6)
ENTRY_STOCK = bytes.fromhex("089ce80a089c5e05")
NOP16 = bytes.fromhex("0100")                # the firmware's own 16-bit NOP (sw 0x1c9447)
LOOKUP_DM = 0x25D748                         # frame nibble -> machine type, 8 words
LOOKUP_STOCK = (0, 1, 2, 3, 4, 0, 0, 0)
MACHINE6 = 6                                 # RESONATOR: lookup[6] = 6 (stock 0, FM Tone)
MACHINE7 = 7                                 # CZ: lookup[7] = 7 (stock 0, FM Tone)
# v0.13: the lookup moves to a 16-entry copy in our region (the frame field indexes it
# unmasked, sw 0x1c295d `R2 = DM(I5, M0)` after `I5 = 0x25d748` at sw 0x1c2958), so the
# machine types can grow past 8. The word before it is 0, as stock's is (0x25d744), so a
# frame value of -1 reads FM Tone as before. Types with no engine read 0 (FM Tone).
LOOKUP_SITE_SW = 0x1C2958                    # I5 = 0x25d748
LOOKUP_SITE_STOCK = bytes.fromhex("0f150025d748")   # parcels, MSW first
LOOKUP16_DM = 0x2DEE04                       # 16 words; 0x2dee00 is the [-1] guard (0)
from ..mnm import machines as _mnm_types    # noqa: E402
from ..sampler import machines as _smp_types
from ..mfx import fxmachine as _fxm           # noqa: E402
from ..va import machines as _va_types  # noqa: E402
MACHINE_TYPES = max(16, max(_mnm_types.TYPES, default=0) + 1, max(_smp_types.TYPES) + 1, _fxm.FX_TYPE + 1, _va_types.TYPE + 1)   # v0.26: 17 with a Monomachine machine at 16; v0.59: 21, FM+ at 18..20
SMP_ENGINE_SLOT = 5                          # the engine slot the sample machines borrow
SMP_TYPES = _smp_types.TYPES                 # ONESHOT WERP STRETCH REPITCH GRID SLICE (v0.19); v0.44..v0.634 BOUNCE/FLEX (17)
ENGINES = {5: "PERC", 8: "ONESHOT", 12: "GRID"}   # types with an engine of ours
MNM_TYPES = _mnm_types.TYPES                 # v0.26: the Monomachine machines (PERC's voice, so PERC's slot)
# ep/va: the VA synth (type 18) borrows PERC's engine slot too, so the stock code takes the one
# proven path (a zero lookup word is FM Tone's engine, on the VA's records); its own program, va.asm,
# chained after smp.asm, renders it
VA_TYPES = (_va_types.TYPE,)

# v0.632, the Monomachine effects in the filter slot (dnfw.mfx, docs/mfx.md): the frame's filter
# type indexes a stock map to the DSP's filter number unmasked (sw 0x1c2c43, after `I5 = 0x25d728`
# at sw 0x1c2c37): 0..5 stock's six filters, 6 and 7 none (0), and from 8 on whatever follows --
# the machine lookup's stock table, so 9 and 10 read 1 and 2 and the dispatch set up Multi-Mode
# and the Equalizer on such a track before our loop could say otherwise (runner step mfx, the
# chain's check; measured 2026-11-20). The map moves to a 16-entry copy in our region: stock's
# value for every type but the effects', which read 0 (no filter); the word before it is stock's
# (0x25d724, 2), so a frame value of -1 reads as before.
FMAP_DM = 0x25D728
FMAP_STOCK16 = (2, 1, 3, 2, 4, 5, 6, 0, 0, 0, 1, 2, 3, 4, 0, 0, 0)   # [-1], then types 0..15
FMAP_SITE_SW = 0x1C2C37                      # I5 = 0x25d728
FMAP_SITE_STOCK = bytes.fromhex("0f150025d728")   # parcels, MSW first
FMAP16_DM = 0x2DEE84                         # 16 words; 0x2dee80 is the [-1] guard (stock's)
FMAP_TYPES = 16

IDLE_SITE_SW = 0xB88ABB                      # prvIdleTask's back edge: jump (pc,-0x10)
IDLE_SITE_STOCK = bytes.fromhex("3e07ff00f0ff")
IDLE_RETURN_SW = 0xB88AAB                    # the loop's top: call prvCheckTasksWaitingTermination
CALL_SITE_SW = 0x1C9FB9                      # the handler's `r4 = 0x268438` before `cjump 0x1c2712`
CALL_SITE_STOCK = bytes.fromhex("040f26003884")
# v0.25: the recorder's preview (dnfw.sampler.program.pvmix). The per-block driver's call of
# 0x1c9d3f (the main mix into the SPORT page): `CJUMP 0x1c9d3f (DB)` and its two delay-slot
# pushes, 18 bytes from sw 0x1c9fd2. The site becomes `JUMP PVMIX_SW`; wr_pvmix ends with
# these same three instructions (absolute: the call, its pushes and its return are stock's).
PVMIX_SITE_SW = 0x1C9FD2
PVMIX_SITE_STOCK = bytes.fromhex("04181c003f9dfe5f00814d18c09f1c00da9f")
PVMIX_ROOM = 0x400                           # its place: the last 1 KB of the sample machines' L2 span


class DspError(ValueError):
    pass


def lookup16() -> bytes:
    """the relocated machine lookup: [-1] = 0, then type -> engine slot: the stock five
    and ours as themselves, the sample machines (8..12) to 5 -- PERC's slot, so the stock
    code takes the one path for them the runner and the instrument have proven (the
    record's +0x1b4 copy indexes 8-entry tables at sw 0x1c299f and in the render code; 8
    and above would read past them). PERC and the sample machines tell themselves apart by
    the frame's own type word; one whose machine has no renderer yet stays silent on that
    slot. Any other type reads 0 (FM Tone), as stock answers 5-7."""
    table = [t if t < 5 or t in ENGINES and t < 8 else
             SMP_ENGINE_SLOT if t in SMP_TYPES or t in MNM_TYPES or t == _fxm.FX_TYPE or t in VA_TYPES else 0
             for t in range(MACHINE_TYPES)]   # v0.640: FX on PERC's slot, which renders nothing for it
    return struct.pack(f"<{1 + MACHINE_TYPES}I", 0, *table)


def sw_to_load(sw: int) -> int:
    return LOAD_ALIAS + 2 * sw


def dm_to_load(dm: int) -> int:
    return LOAD_ALIAS + dm


def l2_sw_to_load(sw: int) -> int:
    return L2_LOAD + 2 * (sw - L2_SW)


def _code() -> dict:
    if not CODE.exists():
        raise DspError(f"{CODE.name} is missing: run scripts/gen_waverider_sharc.py")
    return json.loads(CODE.read_text(encoding="utf-8"))


def objects() -> dict[str, bytes]:
    """The committed SHARC objects: PERC, the entry JUMP, the stubs, the filters, the machines."""
    spec = _code()
    return {name: sharc_object.load_bytes(bytes.fromhex(spec[name]["object_parcels_be"]))
            for name in ("perc", "smp", "entry_jump", "idle_load", "idle_jump", "block_count",
                         "entry_mark", "emark_jump", "output_jump", "lookup_ptr", "ping",
                         "pvmix", "pvmix_jump", "lp0", "l1", "pb0_jump", "va", "smear")}   # ep/stretch: SMEAR's stage   # quasmod 1.0: no effects (mfx2*) and no filter map


def pvmix_object() -> bytes:
    """wr_pvmix with its last three instructions (48-bit placeholders) replaced by the
    stock's own call of 0x1c9d3f and its delay-slot pushes (section7 checks the stock has
    exactly these at PVMIX_SITE_SW)"""
    code = objects()["pvmix"]
    site = PVMIX_SITE_STOCK
    from ..sampler.program import PVMIX_TAIL
    code, after = code[:-6], code[-6:]          # the JUMP back to the driver stays
    tail = code[-len(PVMIX_SITE_STOCK):]
    for k, w in enumerate(PVMIX_TAIL):
        c = tail[6 * k:6 * k + 6]               # `R0 = imm32` (17a): its low parcels the immediate
        if c[2:4] != (w >> 16).to_bytes(2, "little") or c[4:6] != (w & 0xFFFF).to_bytes(2, "little"):
            raise DspError(f"pvmix.asm's last instructions are not its placeholders ({tail.hex()})")
    return code[:-len(PVMIX_SITE_STOCK)] + site + after


def spans() -> list[tuple[str, int, bytes]]:
    """(what, load address, payload) of every block this adds, in stream order.

    Each payload is zero-padded up to the next span's start (the last to REGION's
    end), so the region is written end to end and every code object is followed by
    at least 64 bytes of zeros (a zero word is a NOP)."""
    obj = objects()
    from ..sampler import program as SP
    if not (SMP_DEC_DM + 16 * SP.DEC_STRIDE <= SP.RELATCH
            and SP.RELATCH + 16 * SP.RELATCH_WORDS * 4 <= SP.PHASE_ROWS
            and SP.PHASE_END <= PING_CODE_DM):
        raise DspError("sample phase storage overlaps voice or shared-tail storage")
    if _smp_types.STEREO:
        from ..sampler import stereo as ST
        # T8: only unused, boot-zeroed padding may hold the hot stereo saves.
        # PING_T_DM is still RING MOD scratch despite its historical name.
        if not (PING_CODE_DM + len(obj["ping"]) + 64 <= ST.HOT_L1 < ST.HOT_L1 + ST.HOT_BYTES <= MFX_SCRATCH_DM):
            raise DspError("stereo hot L1 state overlaps the shared-tail code")   # quasmod 1.0: no effects' words
        # stereo lane (2026-12-19): the per-slot lists in the effects' old L1, after RING MOD's scratch (its words,
        # 32 floats at +0x40, 16 costs at +0xc0: to +0x100) and before its state; inside ping.asm's zero padding
        if not (MFX_SCRATCH_DM + 0x100 <= ST.SLOT_L1 < ST.SLOT_L1 + ST.SLOT_BYTES <= MFX_STATE_DM
                and ST.SLOT_L1 + ST.SLOT_BYTES <= REGION[1]):
            raise DspError("stereo slot lists overlap RING MOD's scratch or state")
        from ..perc import guard as G      # stereo lane: the owed notes' words, after the slot lists, same region
        if not (ST.SLOT_L1 + ST.SLOT_BYTES <= G.OWED_L1 < G.OWED_END <= MFX_STATE_DM and G.OWED_END <= REGION[1]):
            raise DspError("the owed notes' words overlap the stereo slot lists or RING MOD's state")
    raw = [
        ("the region's start (was the routed blocks; quasmod 1.0: no routing)", REGION[0], b""),
        ("state: save area, PERC scratch, idle_load's counters (zeros)", STATE_DM, bytes(STATE_BYTES)),
        ("PERC state: 16 voices x 128 bytes (zeros)", PERC_STATE_DM, bytes(16 * PERC_STATE_STRIDE)),
        ("idle_load.asm (wr_idle)", IDLE_DM, obj["idle_load"]),
        ("block_count.asm (wr_count)", COUNT_DM, obj["block_count"]),
        ("entry_mark.asm (wr_emark)", EMARK_DM, obj["entry_mark"]),
        ("machine lookup, 16 types ([-1] guard, then the table; v0.13)", LOOKUP16_DM - 4, lookup16()),
        ("sample machines' state: 16 voices x 128 bytes (zeros)", SMP_STATE_DM, bytes(16 * SMP_STATE_STRIDE)),
        ("sample machines' scratch (zeros)", SMP_SCRATCH_DM, bytes(0x100)),
        ("the recorder's staging block: 32 floats (zeros)", SMP_STAGE_DM, bytes(0x80)),
        ("the fast link's scratch and packet buffer (zeros; v0.16)", SMP_LINK_DM, bytes(0x500)),
        ("sample machines' decimators: 16 voices x 48 bytes (zeros; v0.18)", SMP_DEC_DM, bytes(16 * 48)),
        # v0.45: PING removed: ping.asm is the shared tail alone (still at PING_SW; every
        # machine of ours returns through it). PING's state span went with it; the stub pads
        # with zeros to REGION's end, so those bytes still load as zeros.
        ("ping.asm (wr_ping: the shared tail)", PING_CODE_DM, obj["ping"]),
    ]
    out = []
    for k, (what, at, payload) in enumerate(raw):
        end = raw[k + 1][1] if k + 1 < len(raw) else REGION[1]
        if len(payload) > end - at:
            raise DspError(f"{what} ({len(payload)} bytes) does not fit before {end:#x}")
        if "asm" in what and end - at - len(payload) < 64:
            raise DspError(f"{what} leaves fewer than 64 bytes of NOP padding")
        out.append((what, dm_to_load(at), payload + bytes(end - at - len(payload))))
    return out


def _shft_tables() -> bytes:
    from ..shft import live as shft_live
    return shft_live.tables_bytes()[0]


def _md_core():
    from ..md import core
    return core


def _perc_tables() -> bytes:
    from ..perc import machines as perc_machines
    return perc_machines.tables_bytes()[0]


def smear_layout():
    """ep/stretch: SMEAR's stage at these addresses (dnfw.smear.stage.SLayout); its tables in the image
    (READY None: from the first block)"""
    from ..smear import stage as SG
    from ..perc import program as PP
    return SG.SLayout(SMEAR_SCR_L2, SMEAR_MBOX, SMEAR_STATE_DDR, SMEAR_VB_L2, SMEAR_TABLES_DDR,
                      SMEAR_VTABLES_DDR, SMEAR_QSIN_DDR,
                      ((SMEAR_LANE0_W, SMEAR_LANE0_DDR), (SMEAR_LANE1_W, SMEAR_LANE1_DDR)), PP.BUFFERS,
                      pairs=SMEAR_PAIRS_DDR, ready=None, cost=SMEAR_MBOX + 16 * 128,
                      smp_pos=SMP_STATE_DM)   # (the guard's cost words after the mailboxes)


def _smear_tables() -> list[tuple[str, int, bytes]]:
    from ..smear import ddr as SD               # (the committed words: the build needs no numpy)
    return [("SMEAR's voice tables and grain windows (ep/stretch)", SMEAR_VTABLES_DDR, SD.table_bytes("vtables")),
            ("SMEAR's quarter sine (ep/stretch)", SMEAR_QSIN_DDR, SD.table_bytes("qsin")),
            ("SMEAR's transform pairs (ep/stretch)", SMEAR_PAIRS_DDR, SD.table_bytes("pairs"))]


def ddr_spans() -> list[tuple[str, int, bytes]]:
    """(what, load address, payload) of each DDR span (load address = address): the
    machines' and filters' state (zeros, so fill blocks) and tables."""
    return [
        # (v0.45: "PING tables" at PING_TABLES_DDR dropped with PING)
        # v0.31: PERC's amp modulation (AMD) reads SHFT's sine here (dnfw.perc.live.layout).
        # v0.28 dropped this span with SHFT, so AMD read whatever the DDR held: on the
        # instrument any AMD above 0 silenced everything until a reboot (users' reports on
        # v0.29 and v0.30). The sine only; test_waverider_dsp checks every table PERC reads
        # is loaded by a span.
        ("PERC tables", PERC_TABLES_DDR, _perc_tables()),
        ("the DT2 sample reader's coefficients (from the owner's DT2 image; v0.18)", SMP_TABLES_DDR,
         _smp_tables()),
        # quasmod 1.0: no Machinedrum, so no MD tables or P-I delay lines
        ("sample pool: its empty directory's magic and count (v0.17: no test sounds; the +Drive's load in)",
         SMP_POOL_DDR, _smp_pool()[:8]),
        ("sample pool: the rest of its directory and names (zeros)", SMP_POOL_DDR + 8,
         bytes(len(_smp_pool()) - 8)),
] + _smear_tables()                             # ep/stretch: SMEAR's tables, last


def efx_tables_bytes() -> bytes:
    """v0.640: the effects' tables as the table chunk carries them, from MFX2_TABLES_DDR on: CHORUS's LP and
    REVERB's, then (at MC_TABLES_DDR) MNM FILT's and MNM DLY's, the last word MAGIC; 0.648-t16: then (at
    DX_TABLES_DDR) DYNAMIX's, its last word its own MAGIC"""
    a = _mfx2_tables()
    assert len(a) <= MC_TABLES_DDR - MFX2_TABLES_DDR
    b = _mc_tables()
    assert len(b) <= DX_TABLES_DDR - MC_TABLES_DDR
    return (a + bytes(MC_TABLES_DDR - MFX2_TABLES_DDR - len(a)) + b + bytes(DX_TABLES_DDR - MC_TABLES_DDR - len(b))
            + _dx_tables())


def sw_tables_bytes() -> bytes:
    """0.648-t17: SWAVE's tables as the table chunk carries them at SW_TABLES_DDR (after efx_tables_bytes and
    zeros): dnfw.mnm.rom.swave_words in dnfw.mnm.core.SW_TABLES's order, each FLOAT w BY -23, as table_fill stores
    the Monomachine's other tables (exact: |w| < 2^23)"""
    from ..mnm import rom as _rom
    words = _rom.swave_words()
    assert all(-(1 << 23) <= w < (1 << 23) for w in words)
    return struct.pack(f"<{len(words)}f", *(w * 2.0 ** -23 for w in words))


def eqs_tables_bytes() -> bytes:
    """0.648-t18: MNM DLY's EQ and SRR tables (dnfw.mfx2.mnmeqsrr.tables, at 48 kHz) as the table chunk carries them at
    EQS_TABLES_DDR, from the owner's Monomachine OS; the last word their MAGIC"""
    from ..mfx2 import mnmeqsrr as _eqs
    from ..mnm import rom as _rom
    vals = _eqs.tables(_rom.words, 48000.0)
    assert len(vals) == _eqs.TABLE_WORDS
    return struct.pack(f"<{len(vals)}f", *vals)


def _dx_tables() -> bytes:
    """0.648-t16: DYNAMIX's (dnfw.mfx2.dynamix.tables, at 48 kHz) from the owner's Monomachine OS: 513 words"""
    from ..mfx2 import dynamix as _dx
    from ..mnm import rom as _rom
    words = _dx.tables(_rom.words, 48000.0)
    assert len(words) == _dx.TABLE_WORDS
    return struct.pack(f"<{len(words)}I", *words)


def _mc_tables() -> bytes:
    from ..mfx2 import mnmchain as _mc
    from ..mnm import rom as _rom
    vals = _mc.tables(_rom.words)
    return struct.pack(f"<{len(vals)}f", *vals)


def _mfx2_tables() -> bytes:
    """CHORUS's LP coefficients (128), then REVERB's tables (dnfw.mfx2.reverb.tables), at 48 kHz,
    from the owner's Monomachine OS"""
    from ..mfx2 import chorus as _ch, reverb as _rv
    from ..mnm import rom as _rom
    from ..mfx2 import mnmchain as _mc, program as _p2
    vals = _ch.lpk_table(48000.0, _rom.words(0x144AC7, 128)) + _rv.tables(lambda a: _rom.words(a, 1)[0], 48000.0)
    assert len(vals) == _p2.TABLES_BEFORE_MC
    return struct.pack(f"<{len(vals)}f", *vals)


def _perc_sine() -> bytes:
    from ..shft import live as SL
    data, at = SL.tables_bytes()
    return data[at["sin"]:at["pow2"]]


def _smp_tables() -> bytes:
    from ..sampler import program as smp_program
    return smp_program.tables_bytes()


def _smp_pool() -> bytes:
    from ..sampler import live as smp_live
    # v0.17: the Machinedrum's tables needed the DSP image's room, and since v0.16 the
    # +Drive holds the owner's own samples: the build ships an empty pool (the runner puts
    # the test sounds in itself, as the ColdFire's loader would)
    return smp_live.pool_bytes([], SMP_POOL_DDR)


def l2_spans() -> list[tuple[str, int, bytes]]:
    """(what, load address, payload) of what goes in L2: PERC's code, then the sample
    machines', each zero-padded to its span (so at least 64 bytes of NOPs after it)."""
    obj = objects()
    out = []
    for what, name, at, span in (("perc.asm (wr_perc), in L2", "perc", PERC_L2_LOAD, PERC_L2_SPAN),
                                 ("smp.asm (wr_smp), in L2", "smp", SMP_L2_LOAD, SMP_L2_SPAN),
                                 ("lp0.asm (lp0_cmd, the fast link's receiver), in L2", "lp0", LP0_L2_LOAD, LP0_L2_SPAN),
                                 ("l1.asm (l1_cmd, the second link's request task), in L2", "l1", L1_L2_LOAD, L1_L2_SPAN),
                                 ("va.asm (wr_va), in L2 (ep/va)", "va", VA_L2_LOAD, VA_L2_SPAN)):
        code = obj[name]
        if name == "smp":                       # v0.25: wr_pvmix in the span's last 1 KB
            room = PVMIX_L2_LOAD - at
            pv = pvmix_object()
            # (stereo lane, 2026-12-19) smp.asm's last instruction is a branch; the hardware rules want 36
            # parcels (72 bytes) of valid code after it, and its zero padding stays aligned only while it is
            # 72 bytes or more (62 bytes ran misaligned into pvmix: hwrules BRANCH-12)
            if room - len(code) < 72 or PVMIX_ROOM - len(pv) < 64:
                raise DspError(f"smp.asm ({len(code)} bytes) or pvmix.asm ({len(pv)}) leaves fewer than "
                               "72 (smp) or 64 (pvmix) bytes of its room")
            out.append((what, at, code + bytes(room - len(code)) + pv + bytes(PVMIX_ROOM - len(pv))))
            continue
        if span - len(code) < 64:
            raise DspError(f"{name}.asm ({len(code)} bytes) leaves fewer than 64 bytes of its L2 span")
        out.append((what, at, code + bytes(span - len(code))))
    code = obj["smear"]                          # ep/stretch: SMEAR's stage (RIFT v0.16)
    if TST_DETC_L2 - SMEAR_L2_LOAD - len(code) < 256:
        raise DspError(f"smear.asm ({len(code)} bytes) leaves fewer than 256 bytes before TSTRETCH's detector")
    out.append(("smear.asm (wr_smr), in L2 (ep/stretch)", SMEAR_L2_LOAD, code + bytes(256)))
    tst = tst_object()                           # ep/stretch: TSTRETCH's code and data
    out.append(("TSTRETCH's code (csrc/tstretch, selcc; ep/stretch)", TST_L2_LOAD,
                tst["code"] + bytes(TST_CODE_SPAN - len(tst["code"]))))
    out.append(("TSTRETCH's detector code (tkeo.c; ep/stretch)", TST_DETC_L2,
                tst["det_code"] + bytes(TST_DETC_SPAN - len(tst["det_code"]))))
    out.append(("TSTRETCH's data (the mailbox, the engines; ep/stretch)", TST_DATA_L2,
                tst["data"] + bytes(TST_DATA_SPAN - len(tst["data"]))))
    out.append(("SMEAR's stage words, in L2 (zeros: the power-on flag; ep/stretch)", SMEAR_SCR_L2, bytes(128)))
    out.append(("the VA synth's 16 slots, in L2 (zeros; ep/va)", VA_STATE_L2, bytes(VA_STATE_BYTES)))
    # v0.32: the voices' working state (zeros)
    # quasmod 1.0: no Machinedrum voices or DPRO tables; the scratch keeps the voice order the sample machines read
    out.append(("the front door's scratch and the voice order, in L2 (zeros; v0.32)", MNM_SCRATCH_L2,
                bytes(MNM_SCRATCH_BYTES)))
    out.append(("the main mix's tap for the recorder's MAIN, in L2 (zeros; v0.37)", MAIN_TAP_L2,
                bytes(MAIN_TAP_BYTES)))
    if _smp_types.STEREO:                       # stereo stage 3: the R pass's code and its data (zeros)
        from ..sampler import stereo as ST
        code = stereo_object()
        room = ST.DATA_L2 - ST.CODE_L2
        if room - len(code) < 64:
            raise DspError(f"stereo.asm ({len(code)} bytes) leaves fewer than 64 bytes of its L2 room")
        out.append(("stereo.asm (the R pass), in L2", ST.CODE_L2, code + bytes(room - len(code))))
        out.append(("the R pass's channel histories and blocks, in L2 (zeros)", ST.DATA_L2, bytes(ST.DATA_BYTES)))
    return out


def tst_object() -> dict:
    """ep/stretch: TSTRETCH's object (csrc/tstretch/tst.json, scripts/build_tstretch.py): code (memory order), data,
    symbols (name -> address)"""
    spec = json.loads((pathlib.Path(__file__).resolve().parents[3] / "csrc" / "tstretch" / "tst.json").read_text())
    if (int(spec["code_sw"], 16) != TST_SW or int(spec["data_load"], 16) != TST_DATA_L2
            or int(spec.get("det_load", "0"), 16) != TST_DETC_L2):
        raise DspError("csrc/tstretch/tst.json was built for other addresses: run scripts/build_tstretch.py")
    return {"code": sharc_object.load_bytes(bytes.fromhex(spec["object_parcels_be"])),
            "data": bytes.fromhex(spec["data"]),
            "det_code": sharc_object.load_bytes(bytes.fromhex(spec["det_parcels_be"])),
            "symbols": {k: int(v, 16) for k, v in spec["symbols"].items()}}


def stereo_object() -> bytes:
    spec = _code()
    return sharc_object.load_bytes(bytes.fromhex(spec["stereo"]["object_parcels_be"]))


def stereo_jumps() -> list[tuple[int, bytes, bytes]]:
    """(call site sw, the stock CJUMP there, ours): each of the chain's stage calls (ST.SITES),
    pointed at its stage's wrapper in stereo.asm"""
    from ..sampler import stereo as ST
    spec = _code()
    out = []
    jumps = spec["stereo_jumps"]
    if len(jumps) != len(ST.SITES) + len(ST.HOOKS):
        raise DspError("the stereo jumps must cover the stage calls and every hook")
    for (site, k), j in zip(ST.SITES, jumps[:len(ST.SITES)]):
        target = ST.STAGES[k][1]
        stock = sharc_object.load_bytes(bytes.fromhex(f"180400{target:06x}"))
        ours = sharc_object.load_bytes(bytes.fromhex(j["object_parcels_be"]))
        if int(j["at_sw"], 16) != site or len(ours) != len(stock):
            raise DspError(f"the stereo jump for sw {site:#x} is not one CJUMP there")
        out.append((site, stock, ours))
    # stage 4: the sum hook displaces one 48-bit load (the hook performs it)
    for (_name, site, stock_hex), j in zip(ST.HOOKS, jumps[len(ST.SITES):]):
        ours = sharc_object.load_bytes(bytes.fromhex(j["object_parcels_be"]))
        if int(j["at_sw"], 16) != site or len(ours) != 6:
            raise DspError(f"the stereo sum hook for sw {site:#x} is not one JUMP there")
        out.append((site, bytes.fromhex(stock_hex), ours))
    return out


def _check_l2(stock: bytes, span_list) -> None:
    blocks = [b for b in bootstream.walk(stock).blocks if b.count]
    ordered = sorted((at, at + len(payload), what) for what, at, payload in span_list)
    for (lo, hi, name), (next_lo, _next_hi, next_name) in zip(ordered, ordered[1:]):
        if next_lo < hi:
            raise DspError(f"FR-02: L2 overlap: {name} and {next_name}")
    for what, at, payload in span_list:
        lo, hi = at, at + len(payload)
        if lo < L2_IMAGE_END + 0x10000 or hi > L2_NOCACHE - 0x10000:
            raise DspError(f"{what} at {lo:#x}..{hi:#x} is outside {L2_IMAGE_END + 0x10000:#x}.."
                           f"{L2_NOCACHE - 0x10000:#x} (64 KB clear of the stock image and the "
                           "non-cacheable window)")
        for b in blocks:
            if b.target < hi and lo < b.target + b.count:
                raise DspError(f"{what} overlaps the stock block at {b.target:#x}")
    for b in blocks:
        if 0x20000000 <= b.target < 0x20100000 and b.target + b.count > L2_IMAGE_END:
            raise DspError(f"the stock block at {b.target:#x} ends past L2_IMAGE_END")


def _gran_tables() -> bytes:
    from ..grain import live as gran_live
    return gran_live.tables_bytes()[0]


def _check_ddr(stock: bytes, span_list) -> None:
    blocks = [b for b in bootstream.walk(stock).blocks if b.count]
    for what, at, payload in span_list:
        lo, hi = at, at + len(payload)
        if lo < DDR_FLOOR or hi > 0x88000000:
            raise DspError(f"{what} at {lo:#x} is outside {DDR_FLOOR:#x}..0x88000000")
        for b in blocks:
            if b.target < hi and lo < b.target + b.count:
                raise DspError(f"{what} overlaps the stock block at {b.target:#x}")
    ordered = sorted((at, at + len(p), w) for w, at, p in span_list)
    for (a0, a1, w0), (b0, b1, w1) in zip(ordered, ordered[1:]):
        if b0 < a1:
            raise DspError(f"{w0} and {w1} overlap")


def runtime_ddr() -> list[tuple[str, int, int]]:
    """v0.644 (owner, 2026-11-27: a sample loaded on a sample machine sounded bitcrushed; bank A "protected
    against any potential code getting written where sample banks for bank A should be"): every DDR region our
    DSP code WRITES while it runs, as (what, first byte, end). _check_ddr sees only what the boot stream
    loads; these are filled at run time, so nothing checked them against each other or the sample pool.
    v0.642 doubled the effects' rooms (BUF_STRIDE 0x20000 -> 0x40000); checked here, they end at 0x81800000,
    far below the pool (0x84000000). The effects' tables and the route record sit in rooms the pool keeps for
    them (TABLE_AREA, its directory page at +0xF40), not in its sample frames"""
    from ..sampler import machines as _SM
    return [                                    # quasmod 1.0: no effects' rooms, no Machinedrum lines
        ("the sample pool (its directory, the samples of bank A, the recordings, the slice and table areas)",
         SMP_POOL_DDR, SMP_POOL_DDR + _SM.POOL_BYTES),
        ("SMEAR's tables, voice states and lanes (ep/stretch)", SMEAR_DDR, SMEAR_DDR_END),
        ("TSTRETCH's keyframe rings, transient cuts and detector (ep/stretch)", TST_DDR, TST_DDR_END),
    ]


def check_runtime_ddr() -> None:
    """v0.644: runtime_ddr()'s regions above stock's DDR (DDR_FLOOR), and none sharing a byte with the sample
    pool or the Machinedrum's lines (the RING MOD rooms lie inside the effects' rooms by design: one filter
    slot a track, and RING MOD writes no room)"""
    regs = runtime_ddr()
    for what, lo, hi in regs:
        if lo < DDR_FLOOR or hi <= lo:
            raise DspError(f"{what} at {lo:#x}..{hi:#x} reaches below {DDR_FLOOR:#x} (stock's DDR)")
    pool = [r for r in regs if r[1] == SMP_POOL_DDR]
    for what, lo, hi in regs:
        for pw, plo, phi in pool:
            if (what, lo, hi) != (pw, plo, phi) and lo < phi and plo < hi:
                raise DspError(f"{what} ({lo:#x}..{hi:#x}) overlaps {pw} ({plo:#x}..{phi:#x})")


def placements() -> list[dict]:
    out = [{"what": what, "load_address": f"{at:#010x}", "dm_byte": f"{at - LOAD_ALIAS:#08x}",
            "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
           for what, at, payload in spans() + ddr_spans() + l2_spans()]
    obj = objects()
    out += [{"what": f"patch: entry JUMP {COUNT_SW:#x} (the block counter, then PERC) + NOP at sw 0x1c9448",
             "load_address": f"{sw_to_load(ENTRY_SW):#010x}",
             "bytes": len(obj["entry_jump"]) + len(NOP16),
             "stock": ENTRY_STOCK.hex(), "new": (obj["entry_jump"] + NOP16).hex()},
            {"what": f"patch: the machine lookup's base at sw {LOOKUP_SITE_SW:#x}, I5 = 0x25d748 -> "
                     f"{LOOKUP16_DM:#x} (16 types)",
             "load_address": f"{sw_to_load(LOOKUP_SITE_SW):#010x}", "bytes": 6,
             "stock": sharc_object.load_bytes(LOOKUP_SITE_STOCK).hex(), "new": obj["lookup_ptr"].hex()},
            {"what": f"patch: the idle loop's back edge at sw {IDLE_SITE_SW:#x} -> JUMP {IDLE_SW:#x}",
             "load_address": f"{l2_sw_to_load(IDLE_SITE_SW):#010x}", "bytes": len(obj["idle_jump"]),
             "stock": IDLE_SITE_STOCK.hex(), "new": obj["idle_jump"].hex()},
            {"what": "BUG-04: clock stamp after the driver's SPORT write",
             "load_address": f"{sw_to_load(OUTPUT_SITE_SW):#010x}", "bytes": 6,
             "stock": OUTPUT_STOCK.hex(), "new": obj["output_jump"].hex()},
            {"what": f"patch: the driver's call of 0x1c9d3f at sw {PVMIX_SITE_SW:#x} -> JUMP {PVMIX_SW:#x} "
                     "(the recorder's preview, then the same call)",
             "load_address": f"{sw_to_load(PVMIX_SITE_SW):#010x}", "bytes": len(PVMIX_SITE_STOCK),
             "stock": PVMIX_SITE_STOCK.hex(), "new": (obj["pvmix_jump"] + PVMIX_SITE_STOCK[6:]).hex()},
            {"what": f"patch (the second link): the PB_00 pin callback at sw {PB0_SITE_SW:#x} -> JUMP {PB0_SW:#x} "
                     "(the DT2's: end the transfer, wake the request task)",
             "load_address": f"{sw_to_load(PB0_SITE_SW):#010x}", "bytes": 6,
             "stock": PB0_SITE_STOCK.hex(), "new": obj["pb0_jump"].hex()}]
    return out


def _check_free(stock: bytes, span_list) -> None:
    blocks = [b for b in bootstream.walk(stock).blocks if b.count]
    for what, at, payload in span_list:
        lo, hi = at, at + len(payload)
        if not (dm_to_load(REGION[0]) <= lo and hi <= dm_to_load(REGION[1])):
            raise DspError(f"{what} at {lo:#x} leaves the block-1 region {REGION}")
        for b in blocks:
            if b.target < hi and lo < b.target + b.count:
                raise DspError(f"{what} at {lo:#x}+{len(payload):#x} overlaps the stock "
                               f"block at {b.target:#x}+{b.count:#x}")
    if not (STOCK_BLOCK1_END <= REGION[0] and REGION[1] <= DM_CACHE_32K):
        raise DspError(f"the region {REGION} is not between block 1's last stock byte and a 32 KB DM cache")
    ordered = sorted((at, at + len(p), w) for w, at, p in span_list)
    for (a0, a1, w0), (b0, b1, w1) in zip(ordered, ordered[1:]):
        if b0 < a1:
            raise DspError(f"{w0} and {w1} overlap")


IDLE_STATE_BYTES = 0x40                      # idle: saves, LAST, total, passes, BEFORE, AFTER; count: blocks, saves, MARK; MARK0


def idle_spans() -> list[tuple[str, int, bytes]]:
    """The idle stub's own blocks: its zeroed state, and its code padded to table 0."""
    code = objects()["idle_load"]
    end = COUNT_DM                           # block_count.asm follows (W5: tables are in DDR)
    if end - IDLE_DM - len(code) < 64:
        raise DspError("idle_load.asm leaves fewer than 64 bytes of NOP padding")
    return [("idle_load state (zeros)", dm_to_load(IDLE_STATE_DM), bytes(IDLE_STATE_BYTES)),
            ("idle_load.asm (wr_idle)", dm_to_load(IDLE_DM), code + bytes(end - IDLE_DM - len(code)))]


def _check_stock(stock: bytes) -> None:
    digest = hashlib.sha256(stock).hexdigest()
    if digest != STOCK_SHA256:
        raise DspError(f"section 7 sha256 {digest[:12]}... is not stock DN2 1.11's "
                       f"({STOCK_SHA256[:12]}...)")


def _check_idle_site(stock: bytes, obj: dict) -> None:
    if len(obj["idle_jump"]) != len(IDLE_SITE_STOCK):
        raise DspError(f"the idle JUMP is {len(obj['idle_jump'])} bytes, not {len(IDLE_SITE_STOCK)}")
    if bootstream.read_span(stock, l2_sw_to_load(IDLE_SITE_SW), len(IDLE_SITE_STOCK)) != IDLE_SITE_STOCK:
        raise DspError("sw 0xb88abb is not the stock idle loop's `jump (pc,-0x10)`")


# A run of zeros this long or longer inside a payload goes into the stream as a fill
# block (16 bytes, no payload) instead of as bytes. The stock stream does exactly this
# into the same L1 block (e.g. 36 bytes at 0x2dd328): the memory after boot is the
# same, byte for byte, and the stream is shorter -- the DSP upload budget is the
# stream's length (2026-10-14).
FILL_MIN = 64


def _blocks(at: int, payload: bytes) -> bytes:
    """`payload` at load address `at`, as payload blocks with every 4-aligned run of
    at least FILL_MIN zero bytes as a fill block."""
    out, i, n, start = [], 0, len(payload), 0
    while i < n:
        if i % 4 == 0 and payload[i] == 0:
            j = i
            while j < n and payload[j] == 0:
                j += 1
            k = i + ((j - i) // 4) * 4           # whole words only
            if k - i >= FILL_MIN:
                if start < i:
                    out.append(bootstream.block(at + start, payload[start:i]))
                out.append(bootstream.block(at + i, flags=bootstream.FLAG_FILL, count=k - i))
                start = i = k
                continue
            i = max(j, i + 1)
        else:
            i += 1
    if start < n:
        out.append(bootstream.block(at + start, payload[start:]))
    return b"".join(out)


def _finish(out: bytearray) -> bytes:
    result = bytes(out)
    walked = bootstream.walk(result)
    if not walked.complete or walked.stopped_at != len(result):
        raise DspError(f"the result does not walk as a boot stream ({walked.reason})")
    return result


def section7_idle_only(stock: bytes) -> bytes:
    """Stock DN2 1.11's section 7 plus the idle-time stub and nothing else: the stock
    engine, measured. Refuses anything but stock."""
    _check_stock(stock)
    obj = objects()
    _check_idle_site(stock, obj)
    added = idle_spans()
    _check_free(stock, added)
    out = bytearray(bootstream.insert_before_final(
        stock, b"".join(bootstream.block(at, payload) for _, at, payload in added)))
    bootstream.write_span(out, l2_sw_to_load(IDLE_SITE_SW), obj["idle_jump"])
    return _finish(out)


def section7(stock: bytes) -> bytes:
    """DN2 1.11's section 7 -> the mod's. Refuses anything else."""
    digest = hashlib.sha256(stock).hexdigest()
    if digest != STOCK_SHA256:
        raise DspError(f"section 7 sha256 {digest[:12]}... is not stock DN2 1.11's "
                       f"({STOCK_SHA256[:12]}...)")
    obj = objects()
    entry = obj["entry_jump"] + NOP16
    if len(entry) != len(ENTRY_STOCK):
        raise DspError(f"the entry patch is {len(entry)} bytes, not {len(ENTRY_STOCK)}")
    if bootstream.read_span(stock, sw_to_load(ENTRY_SW), len(ENTRY_STOCK)) != ENTRY_STOCK:
        raise DspError("sw 0x1c9448 is not the stock `i5=dm(-0x18,i6); r10=dm(-0x22,i6)`")
    if len(obj["idle_jump"]) != len(IDLE_SITE_STOCK):
        raise DspError(f"the idle JUMP is {len(obj['idle_jump'])} bytes, not {len(IDLE_SITE_STOCK)}")
    if bootstream.read_span(stock, l2_sw_to_load(IDLE_SITE_SW), len(IDLE_SITE_STOCK)) != IDLE_SITE_STOCK:
        raise DspError("sw 0xb88abb is not the stock idle loop's `jump (pc,-0x10)`")
    if bootstream.read_span(stock, sw_to_load(CALL_SITE_SW), len(CALL_SITE_STOCK)) != CALL_SITE_STOCK:
        raise DspError("sw 0x1c9fb9 is not the stock `r4 = 0x268438`")
    if bootstream.read_span(stock, sw_to_load(PVMIX_SITE_SW), len(PVMIX_SITE_STOCK)) != PVMIX_SITE_STOCK:
        raise DspError("sw 0x1c9fd2 is not the stock `CJUMP 0x1c9d3f (DB)` and its two pushes")
    if (len(obj["output_jump"]) != 6 or
            bootstream.read_span(stock, sw_to_load(OUTPUT_SITE_SW), 6) != OUTPUT_STOCK):
        raise DspError("BUG-04: the stock SPORT return at 0x1c9fdb must be MODIFY(I7, 2) (NW)")
    if len(obj["pvmix_jump"]) != 6:
        raise DspError("the preview's JUMP is not one 48-bit instruction")
    if len(obj["pb0_jump"]) != 6 or bootstream.read_span(stock, sw_to_load(PB0_SITE_SW), 6) != PB0_SITE_STOCK:
        raise DspError("sw 0x1ca6a7 is not the stock `R4 = DM(0x2c0078)`, or its JUMP is not one 48-bit instruction")
    if len(obj["emark_jump"]) != len(CALL_SITE_STOCK):
        raise DspError(f"the entry-mark JUMP is {len(obj['emark_jump'])} bytes, not {len(CALL_SITE_STOCK)}")
    lookup = struct.unpack("<8I", bootstream.read_span(stock, dm_to_load(LOOKUP_DM), 32))
    if lookup != LOOKUP_STOCK:
        raise DspError(f"the machine lookup is {lookup}, not stock {LOOKUP_STOCK}")
    if bootstream.read_span(stock, sw_to_load(LOOKUP_SITE_SW), 6) != sharc_object.load_bytes(LOOKUP_SITE_STOCK):
        raise DspError("sw 0x1c2958 is not the stock `I5 = 0x25d748`")
    if len(obj["lookup_ptr"]) != 6:
        raise DspError("the lookup pointer patch is not one 48-bit instruction")
    added = spans()
    _check_free(stock, added)
    ddr = ddr_spans()
    _check_ddr(stock, ddr)
    check_runtime_ddr()                     # v0.644: what the DSP writes at run time, against the samples
    l2 = l2_spans()
    _check_l2(stock, l2)

    out = bytearray(bootstream.insert_before_final(
        stock, b"".join(_blocks(at, payload) for _, at, payload in added + ddr + l2)))
    bootstream.write_span(out, sw_to_load(ENTRY_SW), entry)
    bootstream.write_span(out, sw_to_load(LOOKUP_SITE_SW), obj["lookup_ptr"])
    bootstream.write_span(out, l2_sw_to_load(IDLE_SITE_SW), obj["idle_jump"])
    bootstream.write_span(out, sw_to_load(CALL_SITE_SW), obj["emark_jump"])
    bootstream.write_span(out, sw_to_load(OUTPUT_SITE_SW), obj["output_jump"])
    bootstream.write_span(out, sw_to_load(PVMIX_SITE_SW), obj["pvmix_jump"])
    bootstream.write_span(out, sw_to_load(PB0_SITE_SW), obj["pb0_jump"])
    if _smp_types.STEREO:  # FR-02: assert every stock hook before patching
        for site, stock_call, ours in stereo_jumps():
            at = sw_to_load(site)
            if bootstream.read_span(stock, at, len(stock_call)) != stock_call:
                raise DspError(f"FR-02: stereo hook {site:#x} does not match stock")
            bootstream.write_span(out, at, ours)
    result = bytes(out)
    walked = bootstream.walk(result)
    if not walked.complete or walked.stopped_at != len(result):
        raise DspError(f"the result does not walk as a boot stream ({walked.reason})")
    return result
