| v0.633: MACHINE SEL's picture (msel.c msel_picture): its draw's two jsr 0x401157fc
| (0x4005b8ac SYN, 0x4005b992 FLTR) come here with (canvas, image, x, y, mode) on the stack and
| the view in a2 (its draw's own register, from its first argument, 0x4005b7e0). The five are
| copied into a frame of their own with the view in front: msel_picture(view, canvas, image, x, y,
| mode). Its own frame, because a C function owns its argument slots: GCC's tail call to the stock
| picture writes the stock call's arguments over them (in the emulator, the first build that
| passed this frame through overwrote the return address, and MACHINE SEL faulted on the first
| machine without a logo). d0 is not read after (both sites go on to a pea).
| (quasmod 1.0: moved here from mfx_hooks.S, which went with the effects)

        .text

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
