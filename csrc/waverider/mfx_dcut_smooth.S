| The native smoother's only frame allocation/return are replaced with a
| four-byte larger frame. Its only argument read is displaced here; the
| entire smoothing loop and auxiliary memcpy remain native and unchanged.
| Native D2-D6/A2-A3 save slots stay at SP+0..27; SP+28 holds our local mask.
        .text
        .globl mfx_dcut_smooth_enter
mfx_dcut_smooth_enter:
        lea     -32(%sp), %sp
        movem.l %d2-%d6/%a2-%a3, (%sp)
        movea.l 36(%sp), %a3
        move.l  %a3, -(%sp)
        jsr     mfx_dcut_smooth_mask
        addq.l  #4, %sp
        move.l  %d0, 28(%sp)
| D0/D1/A0/A1 are all defined by the native loop before their first use.
        jmp     0x400db136

        .globl mfx_dcut_smooth_exit
mfx_dcut_smooth_exit:
        tst.l   28(%sp)
        beq.s   1f
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        move.l  44(%sp), -(%sp)
        jsr     mfx_dcut_smooth_correct
        addq.l  #4, %sp
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
1:      movem.l (%sp), %d2-%d6/%a2-%a3
        move.l  #0x800068e4, %d0
        lea     32(%sp), %sp
        rts
