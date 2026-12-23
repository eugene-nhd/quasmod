# TSTRETCH's engine (ep/stretch)

heavylight industries' keyframe time-stretch engine and transient detector, from
<https://github.com/heavylight-industries/keyframer-lab> (commit aec959c6), GNU AGPL-3.0, as this project.

- `kf.c`, `kf.h`, `tkeo.c`, `tkeo.h`: heavylight's files with two changes, made by `scripts/tst_mkpatch.py` (a stereo
  frame's mid feeds the analyzer; both channels out). `kf_grow_lo.c` is kf.c's own left-side analyzer, apart: the host bench's reference (the DSP runs kf_grow_lo.s).
- `kf_run.s`, `kf_grow_hi.s`, `kf_grow_lo.s`: the hot loops written for the SHARC by `scripts/gen_tst_asm.py`, bit-exact to the C.
- `tk_fast.s`: the transient detector's frames (`tk_fast`), its onset walks (`tk_onset`) and word clears (`tk_zero`), written by `scripts/gen_tk_asm.py`, bit-exact to heavylight's C (tkeo.c's `tk_fastio` interface; heavylight names a `tk.asm` but does not publish it, so this one is ours).
- `tst.c`, `tst.h`: the glue: one engine a track, the mailbox smp.asm fills, the HITS detector once a block.
- `bridge.s`: the entry smp.asm jumps to; it saves every register, runs `tst_block` on its own stack, restores.
- `tst.json`: the linked object (`scripts/build_tstretch.py`, selache's selcc/selas/seld at fixed L2 addresses).
