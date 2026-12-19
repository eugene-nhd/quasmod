// l1.asm -- L2 the Digitakt II's way (drive lane, TEST BUILD ONLY): saving a recording over the second link.
//
// ../../notes/DRIVE-LINK.md "L2 the DT2's way". The DT2's sound chip answers the CF's requests over SPI1 (slave, DMA
// rings) in a FreeRTOS task, "RPC dispatcher" (0x1c3bf0, created at start-up by 0x1c3f57); the CF sends a request on
// DSPI1, pulses its port B bit 4 (here: PB_00, whose pin callback ends the transfer and wakes the task), and reads
// the answer when PA_3 flips (its IRQ1). Our sound chip has the same pin callback's first half (0x1ca6a7) and the
// same FreeRTOS, but no such task: this file is that task and the callback's second half. Assembled by
// scripts/l1_gen.py ({NAME} = its constants, @label = an address).
//
// Entries: CODE_SW   l1_cmd (CMD_L1, dnfw.sampler.l1probe: OP stored, then a JUMP here with R12 = return - 1)
//          CODE_SW+3 the PB_00 callback (stock 0x1ca6a7's first instruction is a JUMP here)
//   op 1 ARM:  once a power-on: open SPI1 (stock 0x1cc753, as DN2's unused 0x1ca63e), its six set-up calls, the
//              rings (2 KB each way, as the DT2's 0x1c7d09), then the task (FreeRTOS xTaskCreate 0xb88839: 1000
//              words, priority 1, as the DT2's). The DT2 does this at its start-up; ours when the CF asks at power-on.
//   other ops: nothing (the command only reports).
//   PB_00:     the transfer ended (stock 0x1cbac0, as the DT2's 0x1c7f16 does with 0x1c9342), the task notified
//              (0xb88e41, as the DT2's 0xb86765), a yield if it woke a higher task (IRPTL bit 31, as the DT2's).
//              Before ARM: nothing (stock would end a transfer through a null handle).
//   the task:  the DT2's loop: wait (0xb891fa, as 0xb86b1e), serve when the count is 1. Request 4 (the DT2's
//              number): {u16 4, u16 flag, u32 pool byte offset, u32 frames}, big-endian; frames 1..1024, word
//              aligned, inside the pool. The frames copied into the send buffer (the DT2 converts float to int16
//              into its buffer; ours are int16 already), the rings put back to their start, PA_3 flipped (0x1ca6b7,
//              the DT2's 0x1c7f45). Anything else: counted in BAD, the rings put back, no answer (the CF gives up
//              on that piece; the DT2 neither answers nor puts its rings back).
// Only C's scratch registers are used without saving; l1_cmd puts I4, I5, I13, M4, R3, R5, R6 and R9 back.

.SECTION/PM seg_pmco;

.GLOBAL l1_cmd.;
l1_cmd.:
      JUMP @cmd_in;
.GLOBAL l1_pb0.;
l1_pb0.:
      JUMP @pb0;
@cmd_in:
      DM({SAVE}) = R12;
      R2 = I4;
      DM({SAVE}+0x4) = R2;
      R2 = M4;
      DM({SAVE}+0x8) = R2;
      R2 = I13;
      DM({SAVE}+0xc) = R2;
      R2 = I5;
      DM({SAVE}+0x10) = R2;
      DM({SAVE}+0x14) = R3;
      DM({SAVE}+0x18) = R5;
      DM({SAVE}+0x1c) = R6;
      DM({SAVE}+0x20) = R9;
      R0 = IMASKP;
      R0 = PASS R0;
      IF NE JUMP @cmd_isr;
      R0 = DM({OP});
      R1 = 1;
      COMP(R0, R1);
      IF NE JUMP @cmd_out;              // anything but ARM: only the report
      R0 = DM({ARMED});
      R0 = PASS R0;
      IF NE JUMP @cmd_out;
      CJUMP @arm (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @arm_back-1;
@arm_back:
      JUMP @cmd_out;
@cmd_out:
      R3 = DM({SAVE}+0x14);
      R5 = DM({SAVE}+0x18);
      R6 = DM({SAVE}+0x1c);
      R9 = DM({SAVE}+0x20);
      R2 = DM({SAVE}+0x10);
      I5 = R2;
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

// arm: open SPI1 and set it up exactly as DN2's own 0x1ca63e does (arguments recorded by scripts/emu_spi1_probe.py
// open), minus its buffer routine 0x1ca59f (size 0, buffers in memory other code uses); then our rings.
@arm:
      MODIFY(I7, -4) (NW);
      R0 = 0;
      DM({HANDLE_AT}) = R0;
      R2 = {HANDLE_AT};
      DM(I7, M7) = R2;
      DM(I7, M7) = R2;
      R4 = 1;                           // SPI1
      R8 = 0;
      R12 = {OBJECT};
      CJUMP {OPEN} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @opened-1;
@opened:
      MODIFY(I7, 2) (NW);
      DM({ERROR}) = R0;
      R0 = PASS R0;
      IF NE JUMP @arm_out;
      R4 = DM({HANDLE_AT});
      R4 = PASS R4;
      IF EQ JUMP @no_handle;
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG1} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c1-1;
@c1:
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG2} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c2-1;
@c2:
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG3} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c3-1;
@c3:
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG4} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c4-1;
@c4:
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG5} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c5-1;
@c5:
      R4 = DM({HANDLE_AT});
      R8 = 1;
      R12 = R4;
      CJUMP {CFG6} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @c6-1;
@c6:
      R2 = {TXBUF};
      DM({TXA}) = R2;
      R2 = {RXBUF};
      DM({RXA}) = R2;
      R2 = 2;
      DM({RXM}) = R2;
      R2 = 0;
      DM({COUNT}) = R2;
      CJUMP @rings (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @ringed-1;
@ringed:
      DM({ERROR}) = R0;
      R0 = PASS R0;
      IF NE JUMP @arm_out;
      R2 = DM({HANDLE_AT});
      DM({HANDLE}) = R2;
      R2 = 0;                           // the task: xTaskCreate(task, "", 1000, 0, 1, &TASK), as the DT2's 0x1c3f57
      DM({TASK}) = R2;
      DM({NAME}) = R2;
      R2 = {TASK};
      DM(I7, M7) = R2;
      R2 = {PRIORITY};
      DM(I7, M7) = R2;
      R2 = 0;
      DM(I7, M7) = R2;
      R4 = @task;
      R8 = {NAME};
      R12 = {STACK};
      CJUMP {CREATE} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @created-1;
@created:
      MODIFY(I7, 3) (NW);
      R1 = 1;
      COMP(R0, R1);                     // pdPASS
      IF NE JUMP @no_task;
      R0 = DM({TASK});
      R0 = PASS R0;
      IF EQ JUMP @no_task;
      R2 = 0;
      DM({ERROR}) = R2;
      R2 = 1;
      DM({ARMED}) = R2;
      JUMP @arm_out;
@no_task:
      R2 = 0x500;
      DM({ERROR}) = R2;
      JUMP @arm_out;
@no_handle:
      R2 = 0x300;
      DM({ERROR}) = R2;
@arm_out:
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// rings: two descriptors a direction, each over COUNT words (MAXWORDS when COUNT is 0) from TXA (send) and RXA
// (receive, step RXM bytes), linked in a ring (the DT2's 0x1c7d09 values:
// CFG 0x100000 both ways, XMOD 2: 16-bit words), handed to the driver (stock 0x1cc019, as DN2's
// 0x1ca59f calls it: handle, {send ring, receive ring}, 2). Restarts both at their first word. Result in R0.
@rings:
      R9 = {MAXWORDS};
      R2 = {DTX}+0x1c;
      DM({DTX}) = R2;
      R2 = {DTX};
      DM({DTX}+0x1c) = R2;
      R2 = {DRX}+0x1c;
      DM({DRX}) = R2;
      R2 = {DRX};
      DM({DRX}+0x1c) = R2;
      R2 = DM({TXA});
      DM({DTX}+0x4) = R2;
      DM({DTX}+0x20) = R2;
      R2 = DM({RXA});
      DM({DRX}+0x4) = R2;
      DM({DRX}+0x20) = R2;
      R2 = 0x100000;
      DM({DTX}+0x8) = R2;
      DM({DTX}+0x24) = R2;
      R2 = 0x100000;
      DM({DRX}+0x8) = R2;
      DM({DRX}+0x24) = R2;
      R2 = DM({COUNT});
      R2 = PASS R2;
      IF EQ R2 = R2 + R9;
      R2 = R2 + R2;                     // 16-bit words: the first descriptor's (the answer and its sum after a request,
      DM({DTX}+0xc) = R2;               // the whole buffer at ARM), the second's the whole buffer: the next request
      DM({DRX}+0xc) = R2;               // lands at the receive buffer's start (the DT2's 0x1c7d09: R4 >> 1, then 0x800)
      R2 = R9 + R9;
      DM({DTX}+0x28) = R2;
      DM({DRX}+0x28) = R2;
      R2 = 2;
      DM({DTX}+0x10) = R2;
      DM({DTX}+0x2c) = R2;
      R2 = DM({RXM});
      DM({DRX}+0x10) = R2;
      DM({DRX}+0x2c) = R2;
      R2 = 0;
      DM({DTX}+0x14) = R2;
      DM({DTX}+0x18) = R2;
      DM({DTX}+0x30) = R2;
      DM({DTX}+0x34) = R2;
      DM({DRX}+0x14) = R2;
      DM({DRX}+0x18) = R2;
      DM({DRX}+0x30) = R2;
      DM({DRX}+0x34) = R2;
      R2 = {DTX};
      DM({BLOCK}) = R2;
      R2 = {DRX};
      DM({BLOCK}+0x4) = R2;
      R2 = 0x202;                       // the template's last two words (DN2 0x2c0464, as 0x1ca59f and the DT2's 0x1c7d09
      DM({BLOCK}+0x8) = R2;             // copy theirs, 0x261cb8): two descriptors a direction, and its flags; without
      R2 = 0x4000;                      // them the driver runs one block and stops (seen on Eugene's unit, drive-l2f/g)
      DM({BLOCK}+0xc) = R2;
      R4 = DM({HANDLE_AT});
      R8 = {BLOCK};
      R12 = 2;
      CJUMP {RINGS} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @rung-1;
@rung:
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// the PB_00 callback (stock 0x1ca6a7 JUMPs here; called by the pin interrupt's dispatcher as a C function)
@pb0:
      R0 = DM({ARMED});
      R0 = PASS R0;
      IF EQ JUMP @pb0_out;
      R4 = DM({HANDLE_AT});
      CJUMP {CLOSE} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @pb0_closed-1;
@pb0_closed:
      DM({CLOSE_RET}) = R0;
      R0 = 0;
      DM({WOKEN}) = R0;
      R4 = DM({TASK});
      R12 = {WOKEN};
      CJUMP {NOTIFY} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @pb0_told-1;
@pb0_told:
      R0 = DM({WOKEN});
      R0 = PASS R0;
      IF EQ JUMP @pb0_out;
      BIT SET IRPTL 0x80000000;
@pb0_out:
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// the task (the DT2's 0x1c3bf0): wait, serve when the count is 1, again
@task:
      CJUMP {WAIT} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @task_woke-1;
@task_woke:
      R1 = 1;
      COMP(R0, R1);
      IF NE JUMP @task;
      CJUMP @serve (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @task_served-1;
@task_served:
      JUMP @task;

// serve: one request from the receive buffer (a C function: the task calls it, and the emulator test)
@serve:
      R2 = I5;
      DM({ISAVE}) = R2;
      R0 = DM({RXBUF});
      DM({REQ}) = R0;
      R1 = FEXT R0 BY 0:16;
      R2 = {REQ_SAVE};
      COMP(R1, R2);
      IF NE JUMP @bad_req;
      R4 = DM({RXBUF}+0x4);             // the pool byte offset, its two halves big-endian
      R8 = LSHIFT R4 BY -16;
      R2 = LSHIFT R4 BY 16;
      R8 = R8 OR R2;
      R4 = DM({RXBUF}+0x8);             // frames
      R12 = LSHIFT R4 BY -16;
      R2 = LSHIFT R4 BY 16;
      R12 = R12 OR R2;
      R2 = 1;
      COMP(R12, R2);
      IF LT JUMP @bad_req;
      R2 = {FRAMES_MAX};
      COMP(R12, R2);
      IF GT JUMP @bad_req;
      R2 = 3;
      R2 = R8 AND R2;
      IF NE JUMP @bad_req;
      R2 = {POOLBYTES};
      COMPU(R8, R2);
      IF GE JUMP @bad_req;
      R2 = R2 - R8;
      R1 = R12 + R12;
      COMPU(R1, R2);
      IF GT JUMP @bad_req;
      R2 = {POOL};
      R8 = R8 + R2;
      I4 = R8;
      I5 = {TXBUF};
      R4 = 1;
      R4 = R12 + R4;
      R4 = LSHIFT R4 BY -1;             // words: frames rounded up to a pair
      R1 = 0;                           // the sum of the words sent, after the 2 KB (not the DT2's)
      LCNTR = R4, DO .l2_copy_end UNTIL LCE;
      R2 = DM(I4, M6);
      R1 = R1 + R2;
.l2_copy_end:
      DM(I5, M6) = R2;
      DM({SUM_AT}) = R1;
      CJUMP @rearm (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @served_rung-1;
@served_rung:
      DM({ERROR}) = R0;
      R0 = PASS R0;
      IF NE JUMP @serve_out;
      CJUMP {TOGGLE} (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @flipped-1;
@flipped:
      R0 = DM({SERVED});
      R1 = 1;
      R0 = R0 + R1;
      DM({SERVED}) = R0;
      JUMP @serve_out;
@bad_req:
      R0 = DM({BAD});
      R1 = 1;
      R0 = R0 + R1;
      DM({BAD}) = R0;
      CJUMP @rearm (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @serve_out-1;
@serve_out:
      R2 = DM({ISAVE});
      I5 = R2;
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

// rearm: both rings back to their start (the send buffer, and the receive buffer the next request lands in), as the
// DT2's 0x1c7d09 after each answer: the first descriptor the answer and its sum (2 KB + 4), the second 2 KB. Result in R0.
@rearm:
      R2 = {TXBUF};
      DM({TXA}) = R2;
      R2 = {RXBUF};
      DM({RXA}) = R2;
      R2 = 2;
      DM({RXM}) = R2;
      R2 = {ANSWER_IN}/4;               // the first descriptor: the answer and its sum, 513 words
      DM({COUNT}) = R2;
      CJUMP @rings (DB);
      DM(I7, M7) = R2;
      DM(I7, M7) = @rearm_rung-1;
@rearm_rung:
      I12 = DM(M7, I6);
      JUMP (M14, I12) (DB);
      RFRAME;
      NOP;

      NOP;                              // never reached: whole instructions after the last jump, for the fetch ahead
      NOP;
      NOP;
      NOP;
      NOP;
      NOP;
.l1_cmd..end:
      .type l1_cmd.,STT_FUNC;
