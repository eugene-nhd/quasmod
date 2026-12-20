# T22 browser and WOFS changes

T22 targets the Digitone II controller and the test runner. The SHARC program matches T21. No changes were made to DTIM, filter coefficients, sample allocation, the disk format or the 1/16 effects reserve.

## Sample folders

The +Drive index has 16,384 entries and 128 folders. The old browser walked the valid slots again on each folder change. The library now counts the entries while validating the index, computes per-folder endpoints and fills the existing 32 KiB list backwards. Each folder gets a contiguous span in ascending slot order. The count, selection and display all use that order. The list ends where the extent scratch begins. The on-disk entries retain their slot numbers.

The new library revision is published after the folder tree and list are ready. A change to the selection or revision invalidates all marked totals. One pass over the mark bits gives the heading count, last marked entry and counts by direct parent. Nested counts still follow the original parent tree. Opening a selected entry uses a binary search. The separate Bank A picker, recorder range and four-count scrolling sensitivity retain their previous behavior.

The test in `test/test_t22_browser.py` builds production C functions against a host fixture and checks slot order, checksums, bounds, nested marks and changes to the library. On the controller emulator a full synthetic library took 12,598,607 instructions to refresh, up from 12,532,297. A subsequent folder switch took at most 2,289 instructions in the four measured cases, down from 2,401,130. These measurements exclude real storage and display latency.

## FILT and F+D

When editing the main filter page, a plain H turn can encounter different stock acceleration or a pause at the midpoint depending on event timing. For filter IDs 11 and 14 and record 49, use the signed count from the dispatched panel event. Retain a signed remainder after rounding to the nearest whole unit at three counts per step. A settled +8, −16, +8 count sequence from 64 must read 67, 61, 64 both on the track and with a step held. Incomplete travel survives a pause. A change of the observed track, kit, filter or first held step starts a new accumulation. Turning a different A–G encoder clears the remainder.

Keep the original first-lock and range handling. Pushed turns, FUNC and the alternate page use their previous path. The signed modulation curve and cutoff ceiling are unchanged. The test in `scripts/emu_plock_detents.py` keeps the individual motion and slot checks and adds endpoint checks at both rates. Independently scheduled UI ticks can yield different intermediate reads.

## Gate coverage

The six-engine live SAMP replay changes the base after recording and checks both steps before and after the firmware's lock-record save/load functions operate in emulated memory. Project storage, the physical encoder and panel display still require separate checks.

`DNFW_CF_PARALLEL=1` allows the boot, sample picker, +Drive, depack, sample list and DSP upload checks to use the existing bounded pool of independent emulator jobs. Dedicated work files, the serial calibration users and the original report order are preserved. A one-worker run remains serial. The standard tests now include T21 and T22 regression coverage. Focused checks do not authorize a release.
