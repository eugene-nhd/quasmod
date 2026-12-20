// lp0_rx.asm -- the fast link (drive lane): receive 4 KB pages on link port 0, as the Digitakt II does.
//
// Stock DN2 1.11 has the link-port driver but nothing that calls it (../../notes/DRIVE-LINK.md). This is
// the missing part: lp0_start opens LP0 and arms one transfer; lp0_done runs when a transfer is complete,
// files the page and arms the next. Assembled by scripts/lp0_rx.py ({NAME} = its constants,
// @label = an absolute address it resolves).
//
// One transfer is 0x401 words: a tag, then 1,024 words. Tag = MAGIC << 24 | n << 20 | s, n 1..8, s + n <= SECTORS:
// the first n x 512 bytes copied to the pool at sector s (base + 512 s). Anything else: counted as refused and
// dropped; memory is not touched.
//
// Each page filed adds its tag and kept words to SUM_A / SUM_B (a += w, b += a, wrapping), which CMD_LINK op 6 reports:
// the main chip compares them with its own after each chunk instead of a separate check (fl4).
//
// Both are C functions (args R4, R8, R12; result R0). Only C's scratch registers are used without saving.

.SECTION/PM seg_pmco;

// lp0_cmd: from our block code (a plain JUMP), R12 = the return address - 1. Starts the link once, for the test's
// pages only; refuses outside a task (IMASKP, the test FreeRTOS's port itself makes). Scratch registers the
// stock code round us may hold in I4, I13 and M4 are put back (R0..R15, I4, I12 and M4: PERC's own save too).
.GLOBAL lp0_cmd.;
lp0_cmd.:
      DM({SAVE}) = R12;
      R2 = I4;
      DM({SAVE}+0x4) = R2;
      R2 = M4;
      DM({SAVE}+0x8) = R2;
      R2 = I13;
      DM({SAVE}+0xc) = R2;
      R0 = DM({STARTED});
      R0 = PASS R0;
      IF NE JUMP @cmd_out;
      R0 = IMASKP;
      R0 = PASS R0;
      IF NE JUMP @cmd_isr;
      R2 = 1;
      DM({STARTED}) = R2;
      R2 = {POOL};
      DM({BASE}) = R2;
      R2 = {SECTORS};
      DM({LIMIT}) = R2;
      CJUMP @lp0_start (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @cmd_out-1;
@cmd_out:
      R2 = DM({SAVE}+0xc);
      I13 = R2;
      R2 = DM({SAVE}+0x8);
      M4 = R2;
      R2 = DM({SAVE}+0x4);
      I4 = R2;
      R12 = DM({SAVE});
      I12 = R12;
      JUMP (M14, I12);
@cmd_isr:
      R2 = 0x100;
      DM({ERROR}) = R2;
      JUMP @cmd_out;

@lp0_start:
      MODIFY(I7, -4) (NW);
      R0 = 0;
      DM({HANDLE}) = R0;
      R2 = {HANDLE};                    // open(port 0, receive, work memory, its size, where the handle goes)
      DM(I7, M7) = R2;
      R2 = {WORK_BYTES};
      DM(I7, M7) = R2;
      R4 = 0;
      R8 = 1;
      R12 = {WORK};
      CJUMP {OPEN} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @opened-1;
@opened:
      MODIFY(I7, 2) (NW);
      DM({ERROR}) = R0;
      R0 = PASS R0;
      IF NE JUMP @start_out;
      R4 = DM({HANDLE});
      R8 = @lp0_done;
      R12 = 0;
      CJUMP {SET_CALLBACK} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @called-1;
@called:
      DM({ERROR}) = R0;
      R0 = PASS R0;
      IF NE JUMP @start_out;
      CJUMP @arm (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @start_out-1;
@start_out:
      R0 = DM({ERROR});
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// arm: write the DMA descriptor (the driver changes it) and submit it. Leaves the driver's result in ERROR.
@arm:
      R2 = 0;
      DM({DESC}) = R2;
      DM({DESC}+0x14) = R2;
      DM({DESC}+0x18) = R2;
      R2 = {BUFFER};
      DM({DESC}+0x4) = R2;
      R2 = 0x100000;
      DM({DESC}+0x8) = R2;
      R2 = {WORDS};
      DM({DESC}+0xc) = R2;
      R2 = 4;
      DM({DESC}+0x10) = R2;
      R4 = DM({HANDLE});
      R2 = 0;                           // 4th argument: ORed into the DMA configuration; 0 = stop after one
      DM(I7, M7) = R2;                  // transfer, as the DT2's (whose driver has no such argument)
      R8 = {DESC};
      R12 = 1;
      CJUMP {SUBMIT} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @submitted-1;
@submitted:
      DM({ERROR}) = R0;
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// lp0_done(parameter, event, buffer): the driver's callback, in interrupt context.
@lp0_done:
      MODIFY(I7, -2) (NW);
      R2 = I5;
      DM(-2, I6) = R2;
      R2 = EMUCLK;
      DM({T0}) = R2;
      R0 = 4;                           // "buffer processed"
      COMP(R8, R0);
      IF NE JUMP @other;
      R0 = DM({BUFFER});
      DM({LAST_TAG}) = R0;
      R1 = LSHIFT R0 BY -24;
      R2 = {MAGIC};
      COMP(R1, R2);
      IF NE JUMP @refuse;
      R4 = LSHIFT R0 BY -20;            // n, the sectors to keep: 1..8
      R2 = 0xf;
      R4 = R4 AND R2;
      IF EQ JUMP @refuse;
      R2 = 8;
      COMP(R4, R2);
      IF GT JUMP @refuse;
      R12 = 0xfffff;                    // s, the first sector
      R12 = R0 AND R12;
      R1 = R12 + R4;
      R2 = DM({LIMIT});
      COMPU(R1, R2);
      IF GT JUMP @refuse;
      R1 = LSHIFT R12 BY 9;
      R2 = DM({BASE});
      R1 = R1 + R2;
      I4 = R1;
      R8 = DM({SUM_A});                 // the running sums (fl4): a += word, b += a over the tag and every word
      R12 = DM({SUM_B});                // kept, since power-on; the main chip keeps the same over what it sent
      R8 = R8 + R0;
      R12 = R12 + R8;
      I5 = {BUFFER}+0x4;
      R4 = LSHIFT R4 BY 7;              // n x 128 words
      LCNTR = R4, DO .lp0_copy_end UNTIL LCE;
      R2 = DM(I5, M6);
      R8 = R8 + R2;
      R12 = R12 + R8;
.lp0_copy_end:
      DM(I4, M6) = R2;
      DM({SUM_A}) = R8;
      DM({SUM_B}) = R12;
      R0 = DM({PAGES});
      R1 = 1;
      R0 = R0 + R1;
      DM({PAGES}) = R0;
      JUMP @again;
@refuse:
      R0 = DM({REFUSED});
      R1 = 1;
      R0 = R0 + R1;
      DM({REFUSED}) = R0;
@again:
      CJUMP @arm (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @done_out-1;
@done_out:
      R2 = EMUCLK;                      // the longest this took, in core cycles
      R1 = DM({T0});
      R2 = R2 - R1;
      R1 = DM({CYCLES});
      R2 = MAX(R2, R1);
      DM({CYCLES}) = R2;
      I12 = DM(M7, I6);
      I5 = DM(-2, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;
// an error event: count it and leave the port off (no retry loop in an interrupt)
@other:
      DM({LAST_EVENT}) = R8;
      R0 = DM({EVENTS});
      R1 = 1;
      R0 = R0 + R1;
      DM({EVENTS}) = R0;
      JUMP @done_out;
      NOP;                              // never reached: whole instructions after the last jump, for the fetch ahead
      NOP;
      NOP;
      NOP;
      NOP;
      NOP;
.lp0_cmd..end:
      .type lp0_cmd.,STT_FUNC;
