| The sample link's hooks in stock code (csrc/sampler/link.c, docs/sampler.md): each
| replaces a few bytes with a `jsr` here, calls the C, and replays what it replaced.
| (v0.20: the frame builder's hook is gone: the frame is stock's again.)

        .text
        .globl  smp_rx_hook

| The SysEx router 0x4012166e at 0x4012169a (was: lea 0x40207ae6,%a3), once per F0
| message other than F0 7E, in the MIDI input task: a0 = a1 = the message, d1 its
| length, d2 its source; those must survive, and d0, d3, a2 are free (the USB probe's
| hook site, docs/usbprobe.md). smp_rx(msg, len, source) only reads the message.
smp_rx_hook:
        lea     -20(%sp), %sp
        movem.l %d0-%d2/%a0-%a1, (%sp)
        move.l  %d2, -(%sp)
        move.l  %d1, -(%sp)
        move.l  %a0, -(%sp)
        jsr     smp_rx
        lea     12(%sp), %sp
        movem.l (%sp), %d0-%d2/%a0-%a1
        lea     20(%sp), %sp
        lea     0x40207ae6, %a3
        rts

| The parameter setter 0x40037b74 at 0x40037be6 (was: movea.l %d0,%a0 ; move.w
| %d3,0x14(%a0,%d2.l*2)), where a turn's value is written into the sound: d0 the sound,
| d2 the slot, d3 the value (values[] at sound + 0x14; objdump prints the 0x14 as "14"). smp_quant (fmt.c) may move the value to the next
| choice of a sample machine's control; d3 leaves as what was written, a0 as d0, every
| other register as it came (the setter goes on to pass d0 and d3 along).
        .globl  smp_quant_hook
smp_quant_hook:
        lea     -12(%sp), %sp
        movem.l %d0-%d1/%a1, (%sp)
        move.l  %d4, -(%sp)                     | v0.32: the record id (the setter's d4)
        move.l  %d3, -(%sp)
        move.l  %d2, -(%sp)
        move.l  %d0, -(%sp)
        jsr     sl_sound_edit
        lea     16(%sp), %sp
        move.l  %d0, %d3
        movem.l (%sp), %d0-%d1/%a1
        lea     12(%sp), %sp
        movea.l %d0, %a0
        move.w  %d3, 0x14(%a0,%d2.l*2)
        rts

| v0.635: the stored-sound LOAD 0x400dd1ea at 0x400dd2ae (was: move.b 244(%a3),%d0 ; move.l
| %d0,%d1, 6 bytes; now jsr here): the stored machine type into d0's low byte and d1 = d0, as
| they were, except that FLEX's old type, 17 (v0.44..v0.63; FLEX is out of the firmware,
| docs/flex-removal.md), comes back as a ONESHOT, 8, so an old project's FLEX track opens as a
| ONESHOT with no sample. Only d0's and d1's low bytes are read after (the bound's mvz.b, the
| and.l of the shi mask), so the moveq's other bytes matter to nothing.
        .globl  smp_load_type
| quasmod 1.0: every retired type (RETIRED_MASK: FLEX's 17 and the Monomachine machines' old types) the same way.
smp_load_type:
        moveq   #0, %d0
        move.b  244(%a3), %d0
        cmpi.l  #31, %d0
        bhi.s   1f
        move.l  #RETIRED_MASK, %d1
        btst    %d0, %d1
        beq.s   1f
        moveq   #RETIRED_AS, %d0
1:      move.l  %d0, %d1
        rts

| The SSI audio ISR 0x40025e36 at 0x40026098 (was: move.l %fp,%d2 ; addi.l #-72,%d2, 8
| bytes; now jsr here and a nop), v0.16: every mode's transmit fill has ended there
| (docs/link-research.md 6c), so smp_tdm(h) writes our packet into slots 8..15 of the
| transmit half h = %fp@(-56) and reads the DSP's from slots 14..15 of the receive half.
| Every register lives on in the ISR, so every one C may touch is kept; d2 leaves as the
| two replayed instructions leave it (the ISR pushes it next).
        .globl  smp_tdm_hook
smp_tdm_hook:
        lea     -20(%sp), %sp
        movem.l %d0-%d2/%a0-%a1, (%sp)
        move.l  -56(%fp), -(%sp)
        jsr     smp_tdm
        addq.l  #4, %sp
        movem.l (%sp), %d0-%d2/%a0-%a1
        lea     20(%sp), %sp
        move.l  %fp, %d2
        addi.l  #-72, %d2
        rts

| v0.38, per-project pools (csrc/sampler/pools.c, docs/project-pools.md): four detours in the
| OS's project code, each entered by a `jmp` (so the stack is as the stock code left it),
| each replaying what it replaced and going on where it left off. They only count and note
| the slot, in the OS's own task; pools.c's poll does the work in the UI task. Each bumps
| smp_blank_req too: the audio ISR's next packets empty the DSP's directory at once, so no
| sample track plays a sample of the old pool while the new one is set up.
|
| ProjectManager's load 0x40042E6E(project, slot, cb), its entry (was: lea -36(%sp),%sp ;
| movem.l %d2-%d5/%a2,(%sp)): a LOAD begins (it may fail: smp_pj_ends says when it is over)
        .globl  smp_pj_begin_hook
smp_pj_begin_hook:
        lea     -36(%sp), %sp
        movem.l %d2-%d5/%a2, (%sp)
        addq.l  #1, smp_pj_begins
        addq.l  #1, smp_blank_req
        jmp     0x40042E76

| .. at 0x40042ED2, reached only when the load and the temp slot's write both succeeded, d5
| the slot (was: move.l %d5,-(%sp) ; move.l %d3,-(%sp) ; jsr 0x4003EB62, the slot set): the
| slot is set as stock sets it, then noted. d0 (the setter's answer) is dead from here (the
| stock code overwrites it at 0x40042EE6); the two pushes stay for 0x40042EE2's lea to pop.
        .globl  smp_pj_loaded_hook
smp_pj_loaded_hook:
        move.l  %d5, -(%sp)
        move.l  %d3, -(%sp)
        jsr     0x4003EB62
        move.l  %d5, smp_pj_slot
        moveq   #1, %d0
        move.l  %d0, smp_pj_last
        addq.l  #1, smp_pj_loads
        jmp     0x40042EDA

| .. its exit 0x40042EE6 (was: move.b %d4,%d0 ; movem.l (%sp),%d2-%d5/%a2 ; lea 36(%sp),%sp,
| then rts at 0x40042EF0): the LOAD is over, whatever came of it. The count first, so the
| move.b sets the flags as stock's did.
        .globl  smp_pj_end_hook
smp_pj_end_hook:
        addq.l  #1, smp_pj_ends
        move.b  %d4, %d0
        movem.l (%sp), %d2-%d5/%a2
        lea     36(%sp), %sp
        rts

| NEW 0x400428C0(project, slot) where it sets the slot, 0x40042AF0 (was: move.l 12(%fp),(%sp) ;
| move.l %a2,-(%sp) ; jsr 0x4003EB62): the slot set as stock sets it, then noted (12(%fp) is
| the slot: -1 for the NEW menu and CLEAR, the slot for a LOAD of an empty one). d0 is dead
| from here (0x40042AFE's call overwrites it before anything reads it).
        .globl  smp_pj_new_hook
smp_pj_new_hook:
        move.l  12(%fp), (%sp)
        move.l  %a2, -(%sp)
        jsr     0x4003EB62
        move.l  12(%fp), %d0
        move.l  %d0, smp_pj_newslot
        moveq   #2, %d0
        move.l  %d0, smp_pj_last
        addq.l  #1, smp_pj_news
        addq.l  #1, smp_blank_req
        jmp     0x40042AFA

| v0.48 (owner, 2026-11-09: KEYBOARD mode should survive grid recording). The RECORD key's
| handler (0x40072cee.., a2 the handler) toggles grid recording (0x40055d72) and then asks
| whether it is now on (jsr 0x40055cca(rec) at 0x40072d74 and 0x40072dca): when it is, stock
| keeps KEYBOARD's state in a2@(136) and turns KEYBOARD off (0x40047002(kbd, 0), kbd =
| a2@(116)). Stock gives it back only when a held RECORD is let go (0x40072e62); a second
| RECORD press that turns grid recording off left KEYBOARD off. Here, in place of that jsr:
| the same question; when the answer is "off" and KEYBOARD was on when grid recording began,
| KEYBOARD is turned back on exactly as stock's own release path does (clear a2@(136), then
| 0x40047002(kbd, 1)). d0 leaves as stock's answer; d1, a0, a1 are scratch at both sites
| (the caller pops the argument and tests d0 next); every other register as it came.
        .globl  kb_rec_hook
kb_rec_hook:
        move.l  4(%sp), -(%sp)                  | rec (the caller's argument)
        jsr     0x40055cca                      | is grid recording on now?
        addq.l  #4, %sp
        tst.b   %d0
        bne.s   1f                              | on: stock goes on to keep and clear KEYBOARD
        tst.b   136(%a2)
        beq.s   1f                              | KEYBOARD was off when it began: nothing to give back
        clr.b   136(%a2)
        moveq   #1, %d0
        move.l  %d0, -(%sp)
        move.l  116(%a2), -(%sp)
        jsr     0x40047002                      | KEYBOARD on again (stock's release path's call)
        addq.l  #8, %sp
        moveq   #0, %d0                         | stock's answer: off
1:      rts

| Digitakt II 1.17 mono WAVE layer (0x4001a456..0x4001a4d9). The absolute
| line-drawer address is bound to its byte-identical Digitone II 1.11 routine.
| Arguments retain the donor ABI: owner, canvas, signed high/low word pairs,
| starting x, centre y, twice the UI gain, sample peak (nonzero).
        .text
        .balign 2
        .globl slc_dt2_wave_mono
        .type slc_dt2_wave_mono,@function
slc_dt2_wave_mono:
        lea -32(%sp),%sp
        movem.l %d2-%d6/%a2-%a4,(%sp)
        move.l 56(%sp),%d4
        suba.l %a2,%a2
        move.l 60(%sp),%d2
        movea.l 44(%sp),%a3
        move.l 52(%sp),%d3
        move.l %d3,%d5
        move.l %d3,%d6
        addi.l #-19,%d5
        addi.l #19,%d6
        lea 0x40113edc,%a4
.Lslc_column:
        pea -1.w
        move.l %d4,%d0
        muls.l (%a3),%d0
        divs.l %d2,%d0
        add.l %d3,%d0
        cmp.l %d0,%d6
        bge.s .Lslc_high
        move.l %d6,%d0
.Lslc_high:
        move.l %d0,-(%sp)
        move.l 4(%a3),%d0
        muls.l %d4,%d0
        divs.l %d2,%d0
        add.l %d3,%d0
        cmp.l %d0,%d5
        ble.s .Lslc_low
        move.l %d5,%d0
.Lslc_low:
        move.l %d0,-(%sp)
        move.l 60(%sp),%d0
        addq.l #8,%a3
        pea (%a2,%d0.l)
        move.l 56(%sp),-(%sp)
        jsr (%a4)
        addq.l #1,%a2
        lea 20(%sp),%sp
        moveq #126,%d0
        cmp.l %a2,%d0
        bne.s .Lslc_column
        movem.l (%sp),%d2-%d6/%a2-%a4
        lea 32(%sp),%sp
        rts
        .size slc_dt2_wave_mono,.-slc_dt2_wave_mono

| Digitakt II 1.17 SourcePageView mono columns 4010efb0..4010f005, also
| present at Digitone II 1.11 40110644. The adapter supplies its bitmap,
| stock SRC geometry and contiguous pair of signed 96-byte contours.
        .text
        .balign 2
        .globl smp_src_mono
        .type smp_src_mono,@function
smp_src_mono:
        lea -40(%sp),%sp
        movem.l %d2-%d7/%a2/%a4-%a6,(%sp)
        move.l 44(%sp),%d2
        movea.l 48(%sp),%a6
        lea -16(%a6),%a6
        lea .Lsrc_geometry,%a2
        lea 0x4017cea4,%a4
        lea 0x40113edc,%a5
        moveq #24,%d3
        clr.l %d5
.Lsrc_column:
        mvs.b 16(%a6),%d4
        move.l 40(%a2),%d1
        subq.l #2,%d1
        move.l #254,%d6
        move.l %d3,%d7
        muls.l %d1,%d4
        divs.l %d6,%d4
        mvs.b 112(%a6),%d0
        muls.l %d1,%d0
        divs.l %d6,%d0
        move.l %d3,%d6
        move.l %d0,-(%sp)
        jsr (%a4)
        move.l %d4,-(%sp)
        add.l %d0,%d6
        jsr (%a4)
        pea 1.w
        move.l %d6,-(%sp)
        sub.l %d0,%d7
        move.l %d7,-(%sp)
        move.l %d5,%d0
        addq.l #1,%d5
        add.l 28(%a2),%d0
        move.l %d0,-(%sp)
        move.l %d2,-(%sp)
        jsr (%a5)
        addq.l #1,%a6
        lea 28(%sp),%sp
        moveq #96,%d1
        cmp.l %d5,%d1
        bne.s .Lsrc_column
        movem.l (%sp),%d2-%d7/%a2/%a4-%a6
        lea 40(%sp),%sp
        rts
        .size smp_src_mono,.-smp_src_mono
        .section .rodata
        .balign 4
.Lsrc_geometry:
        .zero 28
        .long 25,8,96,32

        .text
        .balign 2
        .globl smp_panel_clock_wrap
        .type smp_panel_clock_wrap,@function
| Stock rolls its panel clock by 4096 ticks but leaves the separate timestamps
| for the nine encoder-push releases in the old epoch. Publish the new clock
| and rebase those stamps atomically with respect to the panel UART interrupt.
| A stamp at least 40 ticks old has fully passed stock's release guard.
smp_panel_clock_wrap:
        lea     -16(%sp), %sp
        movem.l %d1-%d3/%a0, (%sp)
        move.w  %sr, %d1
        move.w  #0x2700, %sr
        move.l  %d0, 0x466758b0
        lea     0x445a0d9c, %a0
        moveq   #9, %d2
.Lpanel_stamp:
        move.l  (%a0), %d3
        cmp.l   #4056, %d3
        blt.s   .Lpanel_expired
        sub.l   #4096, %d3
        bra.s   .Lpanel_store
.Lpanel_expired:
        moveq   #-40, %d3
.Lpanel_store:
        move.l  %d3, (%a0)+
        subq.l  #1, %d2
        bne.s   .Lpanel_stamp
        move.w  %d1, %sr
        movem.l (%sp), %d1-%d3/%a0
        lea     16(%sp), %sp
        rts
        .size smp_panel_clock_wrap,.-smp_panel_clock_wrap

| RIFT v0.4: TRK + CLEAR (0x40071e80, "CLEAR TRK %d PRESET") re-initialises the track's sound
| with 0x4004d5f0 (stock's record defaults: 0x400e7d4c). At 0x40071f1e (was: lea 28(%sp),%sp ;
| tst.b %d0) the call has returned: d0.b its success, a3 the track (0..15). fsc_cleared(track)
| (rec.c) then writes a VA track's own defaults over stock's, as MACHINE SEL's commit does
| (the owner, 2026-11-15: a cleared FASCIA track started from WaveTone's and FM Tone's defaults).
| Leaves as stock's two instructions leave: the caller's 28 bytes popped, d0 and the flags of
| tst.b %d0 (rts keeps them); a2-a4 and d2-d7 as they came (callee-saved in C).
        .globl  fsc_clear_hook
fsc_clear_hook:
        move.l  (%sp)+, %a1                     | the return address
        lea     28(%sp), %sp                    | the caller's lea
        move.l  %a1, -(%sp)
        tst.b   %d0
        beq.s   1f                              | refused: nothing more
        move.l  %d0, -(%sp)
        move.l  %a3, -(%sp)
        jsr     fsc_cleared
        addq.l  #4, %sp
        move.l  (%sp)+, %d0
1:      tst.b   %d0
        rts

        .text
        .balign 2
        .globl smp_panel_due
        .type smp_panel_due,@function
| Stock 1.11 panel task, after its tick/divisor compare. A reversal while D
| already has a pending delta is discarded in the stock UART handler. On
| sampler SRC, drain just D on intermediate ticks via the stock send body.
| Preserve the regular all-knob pass, the push debounce and the +/-30 clamp.
| Both entries are jumps. The panel task saves d2-d3/a2-a3 and restores
| them at 0x4011f792. No UI work or view access occurs in the timer.
smp_panel_due:
        bcc.s   .Lpanel_all
        tst.l   0x46675834
        beq.s   .Lpanel_return
        moveq   #15, %d0
        cmp.b   smp_d_owner, %d0
        bcs.s   .Lpanel_return
        move.b  0x42431a6c, %d0
        cmp.b   smp_d_owner, %d0
        bne.s   .Lpanel_return
        tst.l   smp_func_held
        bne.s   .Lpanel_return
        move.l  smp_held_hi, %d0
        btst    #12, %d0
        bne.s   .Lpanel_return
        moveq   #4, %d2
        lea     0x46675834, %a2
        lea     .Lpanel_one, %a3
        jmp     0x4011f716
.Lpanel_one:
        jmp     0x40001896
.Lpanel_all:
        lea     0x46675814, %a2
        jmp     0x4011f70e
.Lpanel_return:
        jmp     0x4011f792
        .size smp_panel_due,.-smp_panel_due

        .globl smp_panel_next
        .type smp_panel_next,@function
| The normal pass uses queue_send directly. The one-item pass uses a tail
| jump to the same routine. a3 survives the call and tags this pass without
| touching the stack, the regular tick counter or any shared scratch word.
smp_panel_next:
        cmpa.l  #0x40001896, %a3
        bne.s   .Lpanel_return
        moveq   #10, %d0
        cmp.l   %d2, %d0
        beq.s   .Lpanel_done
        jmp     0x4011f716
.Lpanel_done:
        jmp     0x4011f78c
        .size smp_panel_next,.-smp_panel_next
