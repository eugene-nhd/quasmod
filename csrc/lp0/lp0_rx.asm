// lp0_rx.asm -- EXPERIMENT (drive lane): receive 4 KB pages on link port 0, as the Digitakt II does.
//
// Stock DN2 1.11 has the link-port driver but nothing that calls it (../../notes/DRIVE-LINK.md). This is
// the missing part: lp0_start opens LP0 and arms one transfer; lp0_done runs when a transfer is complete,
// files the page and arms the next. NOT IN ANY BUILD. Assembled by scripts/lp0_rx.py ({NAME} = its constants,
// @label = an absolute address it resolves).
//
// One transfer is 0x401 words: a tag, then 1,024 words. Tag = a page number in first..limit-1 (unsigned):
// copied to base + page * 4096. Anything else: counted as refused and dropped; memory is not touched.
//
// Both are C functions (args R4, R8, R12; result R0). Only C's scratch registers are used without saving.

.SECTION/PM seg_pmco;

.GLOBAL lp0_start.;
lp0_start.:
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
      R0 = 4;                           // "buffer processed"
      COMP(R8, R0);
      IF NE JUMP @other;
      R0 = DM({BUFFER});
      DM({LAST_TAG}) = R0;
      R1 = DM({LIMIT});
      COMPU(R0, R1);
      IF GE JUMP @refuse;
      R1 = DM({FIRST});
      COMPU(R0, R1);
      IF LT JUMP @refuse;
      R1 = LSHIFT R0 BY 12;
      R2 = DM({BASE});
      R1 = R1 + R2;
      I4 = R1;
      I5 = {BUFFER}+0x4;
      LCNTR = 1024, DO .lp0_copy_end UNTIL LCE;
      R2 = DM(I5, M6);
.lp0_copy_end:
      DM(I4, M6) = R2;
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
.lp0_start..end:
      .type lp0_start.,STT_FUNC;
