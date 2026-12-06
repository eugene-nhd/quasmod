| Extend only DCUT's modulation destination. All non-DCUT paths replay the
| displaced instructions and retain the native arithmetic, order and flags.
        .text
        .globl mfx_dcut_lfo_mod
mfx_dcut_lfo_mod:
        cmpi.l  #78, %d7
        bne.s   2f
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        clr.l   -(%sp)
        move.l  %d0, -(%sp)
        move.l  %a6, -(%sp)
        jsr     mfx_dcut_modulate
        lea     12(%sp), %sp
        cmpi.l  #-1, %d0
        beq.s   1f
        move.l  %d0, (%sp)
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        jmp     0x40137ad0
1:      movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
2:      mvs.w   (%a6), %d1
        add.l   %d1, %d0
        bpl.s   3f
        jmp     0x40137abe
3:      jmp     0x40137ac2

        .globl mfx_dcut_controller_mod
mfx_dcut_controller_mod:
        cmpi.l  #78, %d3
        bne.s   2f
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        lea     0(%a0,%d3.l*2), %a1
        pea     1
        move.l  %d5, -(%sp)
        move.l  %a1, -(%sp)
        jsr     mfx_dcut_modulate
        lea     12(%sp), %sp
        cmpi.l  #-1, %d0
        beq.s   1f
        move.l  %d0, %d4
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        jmp     0x400db21a
1:      movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
2:      sub.l   %d5, %d4
        sats.l  %d4
        add.l   %d4, %d4
        jmp     0x400db20e

        .globl mfx_dcut_pitch_mod
mfx_dcut_pitch_mod:
        cmpi.l  #78, %d5
        bne.s   2f
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        lea     0(%a0,%d5.l*2), %a1
        pea     1
        move.l  %d7, -(%sp)
        move.l  %a1, -(%sp)
        jsr     mfx_dcut_modulate
        lea     12(%sp), %sp
        cmpi.l  #-1, %d0
        beq.s   1f
        move.l  %d0, %d6
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        jmp     0x400db306
1:      movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
2:      sub.l   %d7, %d6
        sats.l  %d6
        add.l   %d6, %d6
        jmp     0x400db2fa
