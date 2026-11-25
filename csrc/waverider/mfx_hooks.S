| v0.633: the Monomachine effects' FLTR pages drawn as the Monomachine's own screen
| (owner, 2026-11-20; docs/mfx.md, "The pages"). The FLTR page's two draws, each
| (view, canvas) from the screen's draw loop (0x4011d38a, view->vtable[16]; d0 not read
| after), begin with a jmp here (dnfw.waverider.coldfire): page 1 (page id 12) at
| 0x4006eabe, page 2 (13) at 0x4006e7d4. mfx_fltr_draw(view, canvas, page) (page.c)
| draws an effect's page and answers 1, and that is the draw; else 0, and the stock draw
| goes on: its first two instructions replayed (.word, byte for byte), then into it.

        .text

        .globl  mfx_f1
mfx_f1:
        clr.l   -(%sp)                          | page 0
        move.l  12(%sp), -(%sp)                 | canvas
        move.l  12(%sp), -(%sp)                 | view
        jsr     mfx_fltr_draw
        lea     12(%sp), %sp
        tst.l   %d0
        beq.s   1f
        rts
1:      .word   0x4fef, 0xff90, 0x48d7, 0x7cfc  | lea -112(%sp),%sp ; movem.l %d2-%d7/%a2-%a6,(%sp)
        jmp     0x4006eac6

        .globl  mfx_f2
mfx_f2:
        moveq   #1, %d0                         | page 1
        move.l  %d0, -(%sp)
        move.l  12(%sp), -(%sp)                 | canvas
        move.l  12(%sp), -(%sp)                 | view
        jsr     mfx_fltr_draw
        lea     12(%sp), %sp
        tst.l   %d0
        beq.s   1f
        rts
1:      .word   0x4fef, 0xffac, 0x48d7, 0x7cfc  | lea -84(%sp),%sp ; movem.l %d2-%d7/%a2-%a6,(%sp)
        jmp     0x4006e7dc

| v0.633: MACHINE SEL's picture (md_page.c msel_picture): its draw's two jsr 0x401157fc
| (0x4005b8ac SYN, 0x4005b992 FLTR) come here with (canvas, image, x, y, mode) on the stack and
| the view in a2 (its draw's own register, from its first argument, 0x4005b7e0). The five are
| copied into a frame of their own with the view in front: msel_picture(view, canvas, image, x, y,
| mode). Its own frame, because a C function owns its argument slots: GCC's tail call to the stock
| picture writes the stock call's arguments over them (in the emulator, the first build that
| passed this frame through overwrote the return address, and MACHINE SEL faulted on the first
| machine without a logo). d0 is not read after (both sites go on to a pea).

        .globl  msel_pic
msel_pic:
        move.l  20(%sp), -(%sp)                 | mode
        move.l  20(%sp), -(%sp)                 | y
        move.l  20(%sp), -(%sp)                 | x
        move.l  20(%sp), -(%sp)                 | image
        move.l  20(%sp), -(%sp)                 | canvas
        move.l  %a2, -(%sp)                     | the view
        jsr     msel_picture
        lea     24(%sp), %sp
        rts

| v0.640 (owner, 2026-11-24: "Holding down func + Transpose Up and Down in the filter menu doesn't update
| the number"): stock keeps the track's pending transpose (FUNC + [+]/[-], applied when FUNC lets go) in
| its main view at +540, +544 its flag, +548 its blink (0x4005beb6). Our pages draw their own left (md_page.c
| kit_box), so its key handler's add (0x4005fbb2: add.l %d3,540(%a2) ; moveq #-36,%d1, 6 bytes) becomes a
| jsr here: the view is kept (tr_view) and the two run as they were
        .globl  tr_pend_stub
tr_pend_stub:
        move.l  %a2, tr_view
        add.l   %d3, 540(%a2)
        moveq   #-36, %d1
        rts

        .data
        .globl  tr_view
        .align  2
tr_view:
        .long   0
