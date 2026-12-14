| 0.648-t27: TRIG MODE SLICES (csrc/sampler/slice_mode.c). Each stub replaces a few bytes of
| stock Digitone II OS 1.11 with a jsr (or, at the play wrapper, a jmp) here, replays what it
| replaced and calls the C. Registers: the C may change d0, d1, a0, a1; each site below says
| which of those are free there.

        .text

| The trig mode getter 0x40049068 at 0x4004908a (was: movea.l %d0,%a0 ; move.l 280(%a0),%d0):
| d0 the settings' object. A stored 1024 reads as SLICES on a SLICE or GRID track, else as
| TRACKS (0). d1, a0, a1 are free (the getter is called as a C function).
        .globl  slm_get_hook
slm_get_hook:
        movea.l %d0, %a0
        move.l  280(%a0), %d0
        cmpi.l  #1024, %d0
        bne.s   1f
        jsr     slm_mode
1:      rts

| The trig mode setter 0x40049098 at 0x400490a2 (was: move.l 16(%sp),%d2 ; cmp.l %d2,%d0, then
| bcs refuses): d0 is 3. 1024 is accepted too (the carry clear); 0..3 as stock.
        .globl  slm_set_hook
slm_set_hook:
        move.l  20(%sp), %d2
        cmpi.l  #1024, %d2
        beq.s   1f
        cmp.l   %d2, %d0
        rts
1:      tst.l   %d2
        rts

| TRIG MODE's menu 0x40073980 at 0x40073a2a (was: moveq #4,%d0 ; cmp.l %d2,%d0 ; beq.w 0x40073b7c):
| d2 the entry; the loop ends after slm_menu_n entries. d0 is free (the loop body sets it).
        .globl  slm_menu_end_hook
slm_menu_end_hook:
        move.l  slm_menu_n, %d0
        cmp.l   %d2, %d0
        bne.s   1f
        move.l  #0x40073B7C, (%sp)
1:      rts

| The trig key handler 0x40058228, mode 1024, at 0x400583cc (was: moveq #1,%d0 ; cmp.l %a4,%d0 ;
| blt.w 0x4005859e, which refused every slice past the first): a3 the key 0..15, a2 the view
| (its owner at 148), d2 the track. a4 leaves as the slice; with none, stock's refusal (no note).
| d0, d1, a0, a1 are free (each is set again before it is read).
        .globl  slm_key_hook
slm_key_hook:
        move.l  %d2, -(%sp)
        move.l  148(%a2), -(%sp)
        move.l  %a3, -(%sp)
        jsr     slm_key
        lea     12(%sp), %sp
        tst.l   %d0
        bne.s   1f
        move.l  #0x4005859E, (%sp)
        rts
1:      movea.l %d0, %a4
        rts

| The KeyboardView's play 0x40057ea0, entered here (was: link.w %fp,#-68 ; moveq #127,%d0): its
| arguments are view, key, track, note, velocity, d3, d4, slice. Stock's other callers pass -1 as
| the slice. T28 returns the event's tagged slice in d0, preserving its low byte for recording.
        .globl  slm_play_hook
slm_play_hook:
        move.l  32(%sp), %d0
        ble.s   1f
        move.l  %d0, -(%sp)
        move.l  16(%sp), -(%sp)
        jsr     slm_play
        addq.l  #8, %sp
        move.l  %d0, 32(%sp)
1:      link.w  %fp, #-68
        moveq   #127, %d0
        jmp     0x40057EA6

| The audio ISR's voice start 0x400269fa, at 0x40026c3e after stock's lock applier (was:
| clr.l 0x4058e550): d2 the voice, -36(%fp) the note. Every register is live here.
        .globl  slm_voice_hook
slm_voice_hook:
        clr.l   0x4058E550
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
| Stock dereferenced this note at 0x40026c24. Skip the ordinary -1 argument.
        movea.l -36(%fp), %a0
        moveq   #-1, %d0
        cmp.l   100(%a0), %d0
        beq.s   2f
        move.l  -36(%fp), -(%sp)
        move.l  %d2, -(%sp)
        jsr     slm_voice
        addq.l  #8, %sp
2:      movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        rts

| [PAGE], mode 1024, at 0x40058a86 (stock set page 1 again); a bra.w to 0x40058750, stock's
| common exit, follows the jsr. a2 the view.
        .globl  slm_page_hook
slm_page_hook:
        move.l  148(%a2), -(%sp)
        jsr     slm_page
        addq.l  #4, %sp
        rts

| The trig LEDs 0x40058d86 at 0x400590cc (was: moveq #3,%d0 ; cmp.l %d4,%d0 ; bne.w 0x4005920a):
| d4 the mode, d2 the LEDs, d6 the active track, a2 the view. Mode 3 (PRESET POOL) goes on as
| stock with d0 = 3; 1024 lights the slices; everything else to 0x4005920a as stock. d1, a0, a1
| are not read before they are set on either path; 0x400590d4 finds d1 as stock left it.
        .globl  slm_led_hook
slm_led_hook:
        moveq   #3, %d0
        cmp.l   %d4, %d0
        beq.s   2f
        cmpi.l  #1024, %d4
        bne.s   1f
        move.l  148(%a2), -(%sp)
        move.l  %d6, -(%sp)
        move.l  %d2, -(%sp)
        jsr     slm_leds
        lea     12(%sp), %sp
1:      move.l  #0x4005920A, (%sp)
2:      rts

| The live recorder 0x40045188 at 0x40045394, its call for the step both its paths reach (new
| trig and merge into one): jsr 0x4004f9d2(ptrack, step, arg) with d3 the ptrack, d2 the step, d4
| the track. Stock's call, then the event's slice from 44(fp) on that same step. d0, d1, a0, a1 are
| free after (0x4004539a calls on).
        .globl  slm_rec_hook
slm_rec_hook:
        move.l  12(%sp), -(%sp)
        move.l  12(%sp), -(%sp)
        move.l  12(%sp), -(%sp)
        jsr     0x4004F9D2
        lea     12(%sp), %sp
        move.l  44(%fp), %d0
        ble.s   1f
        move.l  %d0, -(%sp)
        move.l  %d4, -(%sp)
        move.l  %d2, -(%sp)
        move.l  %d3, -(%sp)
        jsr     slm_rec
        lea     16(%sp), %sp
1:      rts
