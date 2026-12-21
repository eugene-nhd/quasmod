| VA4's frame hook (csrc/va4/frame.c). The site (coldfire.VA4_FRAME_SITE, 0x400274ba) was stock's
| `lea 0x80005e60,%a3`, the frame builder's first instruction: it is now `jsr va4_frame_stub`, which
| calls va4_frame with the ISR's scratch registers kept, then does that lea.

        .text
        .globl  va4_frame_stub
va4_frame_stub:
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        jsr     va4_frame
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        lea     0x80005e60, %a3
        rts
