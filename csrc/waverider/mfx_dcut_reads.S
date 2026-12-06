| The three stock signed-word readers used by live, sound-lock and held-lock
| edits. Each JMP hook leaves native shared epilogues in place. Only D0 is an
| output; D1/A0/A1 survive the C helper, and the ABI preserves D2-D7/A2-A6.
        .text

| 0x40037194: mvs.w 20(A0,D2.l*2),D0 ; bra.s 0x4003719c.
        .globl mfx_dcut_live_read
mfx_dcut_live_read:
        cmpi.l  #78, %d2
        beq.s   1f
        .word   0x7170, 0x2a14
        jmp     0x4003719c
1:
        bsr.w   mfx_dcut_read_sound
        jmp     0x4003719c

| 0x4006414a: movea.l D0,A0 followed by the same signed read. Do not
| overwrite the native epilogue at 0x40064150, including its entry address.
        .globl mfx_dcut_step_read
mfx_dcut_step_read:
        movea.l %d0, %a0
        cmpi.l  #78, %d2
        beq.s   1f
        .word   0x7170, 0x2a14
        bra.s   2f
1:
        bsr.w   mfx_dcut_read_sound
2:
        jmp     0x40064150

| Local subroutine: the native sound pointer and slot, with no kit inference.
mfx_dcut_read_sound:
        lea     -12(%sp), %sp
        movem.l %d1/%a0-%a1, (%sp)
        move.l  %d2, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_sound_value
        addq.l  #8, %sp
        movem.l (%sp), %d1/%a0-%a1
        lea     12(%sp), %sp
        tst.l   %d0
        rts

| 0x4003ce2a: add.l D1,D2 ; add.l D2,D3 ; mvs.w 2(A0,D3.l*2),D0.
| The original function's 16-byte frame leaves track at SP+24 and slot at
| SP+32. D2 now holds the lane index, so use the original arguments instead.
| The absent-lane exit branches directly to the shared epilogue at
| 0x4003ce32. That address MUST remain intact: a hook starting at the four-
| byte MVS would overwrite this branch target with its JMP operand.
        .globl mfx_dcut_lock_read
mfx_dcut_lock_read:
        add.l   %d1, %d2
        add.l   %d2, %d3
        move.l  32(%sp), %d0
        cmpi.l  #78, %d0
        beq.s   1f
        .word   0x7170, 0x3a02
        jmp     0x4003ce32
1:
        .word   0x7170, 0x3a02
        lea     -12(%sp), %sp
        movem.l %d1/%a0-%a1, (%sp)
        move.l  36(%sp), -(%sp)       | original track
        move.l  48(%sp), -(%sp)       | original slot, after the first push
        move.l  %d0, -(%sp)
        jsr     mfx_dcut_lock_value
        lea     12(%sp), %sp
        movem.l (%sp), %d1/%a0-%a1
        lea     12(%sp), %sp
        tst.l   %d0                   | the displaced MVS.W's result flags
        jmp     0x4003ce32

| 0x400de5c2: move.w 2(A4,A0.l),D3 ; blt.s 0x400de5da.
| Native SAVE preserves every word, but LOAD treats all signed-negative
| words as absent. Stored ID105 maps to slot78 (stock's unipolar BWRT, now
| also DCUT). Accept only its new HP range 0x8000..0xfe00. The current kit
| is not authoritative while a pattern loads; the stored ID and decoded
| RAM slot are. 0xffff and other invalid high words retain stock's skip.
| The loop's only incoming branch targets this hook's first instruction.
        .globl mfx_dcut_load_word
mfx_dcut_load_word:
        .word   0x3634, 0x8802
        bge.s   1f
        cmpi.w  #0xfe00, %d3
        bhi.s   2f
        move.l  %d0, -(%sp)
        move.b  (%a4), %d0
        cmpi.b  #105, %d0
        bne.s   3f
        move.b  (%a3), %d0
        cmpi.b  #78, %d0
        bne.s   3f
        move.l  (%sp)+, %d0
1:      jmp     0x400de5c8
3:      move.l  (%sp)+, %d0
2:      jmp     0x400de5da

| Signed lock-count scans used by sequencer eligibility and copy/paste.
| Ordinary positive words retain the native fast path. 0xffff and invalid
| high words skip without a helper call. Save every C caller-saved register,
| save/restore CCR (including X, which TST/MOVE preserve), and replay
| the displaced TST/MOVE after restoring registers, retaining native CCR
| and the exact raw word. The helper accepts only ordinary slot78 HP words;
| extended/arp track-bit records keep their signed behavior.

        .globl mfx_dcut_recount
mfx_dcut_recount:
        .word   0x4a70, 0x1a02
        bge.s   1f
        lea     -20(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.w  %sr, %d1
        move.w  %d1, 16(%sp)
        move.l  4(%sp), %d1           | original index/raw before address setup
        moveq   #0, %d0
        move.w  2(%a0,%d1.l*2), %d0
        adda.l  %a3, %a0
        cmpi.l  #0xfe00, %d0
        bhi.s   3f
        move.l  %d0, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_hp_lock
        addq.l  #8, %sp
        tst.l   %d0
        beq.s   3f
        move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x4a70, 0x1a02
1:      jmp     0x4003cec2
3:      move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x4a70, 0x1a02
        jmp     0x4003cec4

        .globl mfx_dcut_track_copy
mfx_dcut_track_copy:
        .word   0x3582, 0x7a02
        bge.s   1f
        lea     -20(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.w  %sr, %d1
        move.w  %d1, 16(%sp)
        move.l  4(%sp), %d1           | original index/raw before address setup
        move.l  %d7, %d0
        sub.l   %a1, %d0
        lea     (%a2,%d0.l*2), %a0
        moveq   #0, %d0
        move.w  %d2, %d0
        cmpi.l  #0xfe00, %d0
        bhi.s   3f
        move.l  %d0, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_hp_lock
        addq.l  #8, %sp
        tst.l   %d0
        beq.s   3f
        move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3582, 0x7a02
1:      jmp     0x4003d61e
3:      move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3582, 0x7a02
        jmp     0x4003d632

        .globl mfx_dcut_page_paste
mfx_dcut_page_paste:
        .word   0x3b82, 0x1802
        bge.s   1f
        lea     -20(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.w  %sr, %d1
        move.w  %d1, 16(%sp)
        move.l  4(%sp), %d1           | original index/raw before address setup
        movea.l %d6, %a0
        suba.l  %d3, %a0
        suba.l  %d3, %a0
        moveq   #0, %d0
        move.w  %d2, %d0
        cmpi.l  #0xfe00, %d0
        bhi.s   3f
        move.l  %d0, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_hp_lock
        addq.l  #8, %sp
        tst.l   %d0
        beq.s   3f
        move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3b82, 0x1802
1:      jmp     0x400527f4
3:      move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3b82, 0x1802
        jmp     0x4005280a

        .globl mfx_dcut_page_merge
mfx_dcut_page_merge:
        .word   0x3982, 0x1802
        bge.s   1f
        lea     -20(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.w  %sr, %d1
        move.w  %d1, 16(%sp)
        move.l  4(%sp), %d1           | original index/raw before address setup
        movea.l %d5, %a0
        suba.l  %d3, %a0
        suba.l  %d3, %a0
        moveq   #0, %d0
        move.w  %d2, %d0
        cmpi.l  #0xfe00, %d0
        bhi.s   3f
        move.l  %d0, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_hp_lock
        addq.l  #8, %sp
        tst.l   %d0
        beq.s   3f
        move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3982, 0x1802
1:      jmp     0x40053444
3:      move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3982, 0x1802
        jmp     0x4005345a

        .globl mfx_dcut_track_paste
mfx_dcut_track_paste:
        .word   0x3981, 0x9802
        bge.s   1f
        lea     -20(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.w  %sr, %d1
        move.w  %d1, 16(%sp)
        move.l  4(%sp), %d1           | original index/raw before address setup
        movea.l %a4, %a0
        moveq   #0, %d0
        move.w  %d1, %d0
        cmpi.l  #0xfe00, %d0
        bhi.s   3f
        move.l  %d0, -(%sp)
        move.l  %a0, -(%sp)
        jsr     mfx_dcut_hp_lock
        addq.l  #8, %sp
        tst.l   %d0
        beq.s   3f
        move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3981, 0x9802
1:      jmp     0x40053a78
3:      move.w  16(%sp), %d1
        move.w  %d1, %ccr
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     20(%sp), %sp
        .word   0x3981, 0x9802
        jmp     0x40053a8e
