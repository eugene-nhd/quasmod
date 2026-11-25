| v0.640, ROUTE AUDIO TO (csrc/waverider/route.c): the two pieces C cannot be.
|
| rt_name_fn: the menu item's name, a std::function invoker returning a std::string by value, its
| place in a0 (as TRACK LAYERING's own, 0x400b5858): the string made there from our text by stock's
| constructor (0x401ce69e: this, the text, an allocator), its address back in d0.
|
| rt_menu_stub: the SETUP menu builder's (0x400b899c) epilogue's movem (0x400b963e, 6 bytes) becomes
| a jsr here: the menu (a4 there) gets our item (rt_menu_add), then the movem, replayed with our
| return address on the stack, and back to its lea and rts. d0 is not read after the builder.

        .text

        .globl  rt_name_fn
rt_name_fn:
        link.w  %fp, #-4
        move.l  %d2, -(%sp)
        pea     -1(%fp)                         | the allocator (empty)
        pea     rt_name_text
        move.l  %a0, %d2
        move.l  %a0, -(%sp)
        jsr     0x401ce69e
        lea     12(%sp), %sp
        move.l  %d2, %d0
        move.l  -8(%fp), %d2
        unlk    %fp
        rts

        .globl  rt_menu_stub
rt_menu_stub:
        move.l  %a4, -(%sp)
        jsr     rt_menu_add
        addq.l  #4, %sp
        movem.l 12(%sp), %d2-%d7/%a2-%a6        | stock's movem.l 8(%sp), ... (our return address on top)
        rts

        .section .rodata
rt_name_text:
        .asciz  "ROUTE AUDIO TO"
