| VA4's frame hook (csrc/va4/frame.c). The site (coldfire.VA4_FRAME_SITE, 0x400274ba) was stock's
| `lea 0x80005e60,%a3`, the frame builder's first instruction: it is now `jsr va4_frame_stub`, which
| calls va4_lfob (lfob.c) and va4_frame with the ISR's scratch registers kept, then does that lea.

        .text
        .globl  va4_frame_stub
va4_frame_stub:
        lea     -16(%sp), %sp
        movem.l %d0-%d1/%a0-%a1, (%sp)
        jsr     va4_lfob                        | LFO1/LFO2's B routes (lfob.c), before the carriers are filled
        jsr     va4_frame
        movem.l (%sp), %d0-%d1/%a0-%a1
        lea     16(%sp), %sp
        lea     0x80005e60, %a3
        rts

| VA4's pages (csrc/va4/pages.c). 0x400c2474, the page id -> descriptor accessor (stock: ids 0..36, else the empty
| page), began `moveq #36,%d1 ; move.l 4(%sp),%d0`: it is now `jmp va4_desc_stub`. An id of ours: its descriptor;
| any other: stock's, from its third instruction.
        .globl  va4_desc_stub
va4_desc_stub:
        move.l  4(%sp), %d0
        cmpi.l  #37, %d0                        | VA4_PG_FIRST (pages.c asserts it)
        blt.s   1f
        cmpi.l  #45, %d0                        | VA4_PG_FIRST + VA4_PG_N
        bge.s   1f
        move.l  %d0, -(%sp)
        jsr     va4_desc_of
        addq.l  #4, %sp
        rts
1:      moveq   #36, %d1
        move.l  4(%sp), %d0
        jmp     0x400c247a
