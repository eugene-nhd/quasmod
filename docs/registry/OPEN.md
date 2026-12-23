# OPEN: what is open, and the next step for each

Current through stable v0.648 (2026-12-02). When an item closes, move it to **Closed** with the version that closed
it and how that was checked. Labels are never reused.

## Needs the unit

| label | what | known so far | next step |
|---|---|---|---|
| O-01 | **Dropouts at heavy load.** With eight FM tracks plus a sample routed through MnM effects, the DSP's voice guard still cuts the sample at its note's start. | The guard's limit is pessimistic: stock's work after our voices (TAIL) is held at its peak, an eighth of the frame is kept spare, and the limit's floor is a quarter of the frame. In the harness, with the limit at 0.6 of the frame, nothing was left out and nothing overran. MnM Reverb is the costliest of ours (0.060 of a frame). v0.646 made a sample voice's own check fair (30,000 cycles, not 60,000). | Measure where the frame time goes on the unit (the split timer, `docs/sharc-load.md`) to see how much of the margin is real; then the limit can be loosened. Making MnM Reverb cheaper also gives room. |
| O-02 | **The bitcrush-like artifact** (a sample, into MnM Filter, into Reverb), reported by the owner. | Never reproduced in the emulator. Sample memory is ruled out (v0.644: nothing of ours overlaps the pool, and the build refuses a change that would). The likeliest cause is the guard leaving a voice out (O-01). | On the unit with v0.646: does it still happen, and does DSP OVERLOAD show when it does? |
| O-03 | **Elektron Transfer does not see the unit** (owner, 2026-11-27 23:11). | Troubleshooting given: USB CONFIG set to USB MIDI, power order, ports, adapters and hubs, other MIDI gear, Transfer 1.9.5 or later. | The owner's answers to that list. |
| O-04 | **"The level/data knob on an FX track does nothing"** (owner, v0.644). | Not found in the code: LEVEL reaches the FX machine's voice as any track's. | Which track, routed or not, and what plays into it. |
| O-05 | **Physical unit validation.** | RC7 passed the full M4 run (B-19). | Run the stock regression sequence and [v0.648 hardware checks](../../FIRMWARE.md#v0648). |

## Unfinished work

| label | what | known so far | next step |
|---|---|---|---|
| O-06 | **Publishing, partly done.** Since 2026-11-28 the source and v0.646's patcher bundle are public on the fork (D-38). Not done: v0.637 to v0.646 in `FIRMWARE.md`, a page that serves the patcher, announcements. | The upstream's own publishing steps (D-20) are De-Pattern's. | When the owner wants a page or more. |
| O-07 | **The gate's `machines` step takes 99 minutes**, the whole length of a full run on 10 cores. | The bench's summary asks for it to be split (G-35). | Split its sweep across more processes, as `unit` is. |
| O-08 | **Two lines share v0.63.** The published line (v0.64 HOLD, v0.65 BANKS, v0.66 NXT, v0.67 MIDIARP) and this one (v0.631 to v0.646). Their numbers read alike (v0.64 against v0.640 to v0.646). | Only the published line's packer came into this one (v0.636). | The owner's call: bring the published features in, publish this line under a new number, or both. |
| O-09 | **Monomachine Dynamix** (its compressor) is not ported. | The other Monomachine effects are (F-10, F-11). | When the owner wants it. `docs/mfx.md`. |
| O-10 | **Stereo playback and editor follow-up.** | v0.647 implements stereo import, pool audition and playback through four DSP slots. Stereo lane (F-77, 1.0-t961): 8 slots, the guard's time, stereo recording, +Drive and TRIM previews in stereo, per-track STEREO / MONO. Open: the per-voice cost (~20k cycles; F-78's speed-ups, est. ~5k less a stereo voice, wait on a unit reading) limits how many stereo notes fit. | Check channel identity on hardware and evaluate deep zoom and transient finding on stereo samples. |
| O-11 | **MNM FILT's resonance** follows an approximate curve, not the Monomachine's own table. | Recorded at v0.637 and not revisited since. | Check whether MnM Flt+Dly's filter shares it; then use the table. |
| O-12 | **Digitakt II screens not merged:** the preset pool and the bank tabs. | Recorded at v0.637. | Not started. |
| O-13 | **Emulator gap:** on a pattern change while playing, the code that points the live kit at the new pattern's kit does not run in the ColdFire emulator. | `scripts/emu_seq_load.py` sets it as the unit does. | Keep in mind when a check involves pattern changes. |
| O-14 | **Attribution lines in commits.** `docs/HANDOVER.md` (2026-09-22) records the owner's rule "no attribution lines anywhere"; this line's commits carry `Co-Authored-By` and `Claude-Session` lines, as the sessions' tools ask. | | Ask the owner which holds, and record it here as a D- entry. |
| O-20 | **Native stereo lanes for sample voices** (Option B, branch `ep/stereo`). | The wrapper stereo costs ~12.5-14 % of the frame a stereo voice over mono (runner, 2026-12-18); a native lane through the stock stages ~1.8 %, the reader ~6 % of it avoidable. Body order and calling convention traced. | B3: one voice's right lane, native, checked bit for bit on the runner. `docs/stereo-lanes.md`. |
| O-21 | **Resolved (not needed)** · A home for the sample reader's coefficients off DDR | Tried in L1 for F-78: the emulator caught the stock handler (sw 0x1c26da..0x1c26e9) storing 32 records of 84 bytes over 0x2e5b48..0x2e65e8 (through a reply pointer the harness leaves unset), so they went back to DDR. t962 on the unit then showed DDR reads served by the DSP's data cache (341 fewer a block changed nothing), so moving them would gain little. L2 0x200d2000..0x200e8000 is free if it is ever wanted. | Open only: the pointer the stock handler should get in the harness, and whether a unit ever writes 0x2e5b48. |
| O-22 | **VA4 notes start one block (0.67 ms) after their trig** (va4 t58/t59, Eugene 2026-12-22). | On a trig the DN2 sometimes mutes or fades the slot's block after the machines have run: stock's trigger-fade flags 0x2578B8 / 0x2578C8, set under a condition (`comp` at 0x1c31bf), read by 0x1c1f1e and 0x1c244d. A VA4 note starting in that block lost its first block and came in at full level (the pop; t57 readout vs va-pop6.aif). Clearing the flags in VA4's prep (t56) did not help: probably set after VA4 runs. Workaround: the trig block fades the old sound to 0, the note (and its note-off) start the next block, and a note after a sounding voice rises over 4 blocks (t59). Eugene, t59: no pops. Approved sounds are the same samples a block later. That stock machines also start a block late is inferred from the fade's design, not measured. | Later: find what sets the flags and when (the condition at 0x1c31bf, its order against the dispatch), and whether VA4 could clear them after they are set; then the delay could go. `../../notes/VA4.md` (t56-t59). |

## Closed in this line

| what | closed in | how it was checked |
|---|---|---|
| DSP OVERLOAD stayed up with nothing wrong (silent slots were counted every block) | v0.646 | runner step 3g; `emu_fx_load.py`; the full gate (B-17) |
| A sample voice judged against 60,000 cycles, three times its cost | v0.646 | the same |
| Routed audio about 24 dB quieter than its own sound | v0.645 | the SHARC harness (`scripts/emu_fx_load.py`); in the cleared v0.646 |
| The FX machine went silent when its note ended | v0.645 | the same |
| INP did nothing on the MnM effects | v0.644 | in the cleared v0.644 (B-15) |
| Sample bank A "bit crushing": our DSP memory against the sample pool | v0.644 | every region checked; the build refuses an overlap (`dnfw.waverider.dsp.check_runtime_ddr`) |
| Crashes: a VOICES change with ONE SHOT and banks on track 2; two-hop routing | v0.642 | in the cleared v0.642 (B-13) |
| The effects dry on the outputs, no Overbridge sound | v0.638 | in the cleared v0.638 (B-09) |

## v0.647 development evidence

BUG-04 exercises O-01 with late audio frames, skipped voices and high-load controls. Hardware deadline margin and the owner's original multi-track project still need unit measurements. FR-02 implements the four-slot upstream stereo path for imported samples and the pool. The upstream direct +Drive stream and recorder use mono. Tests, operating limits and hardware checks are in the item's NOTES. O-05 tracks physical unit verification.

## v0.648 sampler evaluation

| Item | Evidence | Remaining work |
| --- | --- | --- |
| O-16 · Note on stopped pattern clear | A receiver that had played before routing retained a partly open envelope after a real note-off. Changing to a synth at clear produced about the same peak as a deliberate note. Returning the temporary carrier to idle removed this signal in the assembled SHARC control. The ColdFire clear gesture emitted no new note when paused or stopped. | Verify the original hardware case and distinguish a new note from a wet tail or a discontinuity during routing changes. |

O-15 is closed by owner decision D-41. The sample picker exposes bank A only.

## 0.648-t27

| label | what | known so far | next step |
|---|---|---|---|
| O-17 | **TRIG MODE SLICES is not saved as SLICES.** A project saved with the trig mode on SLICES reloads in TRACKS. | Stock stores the trig mode in one byte; SLICES is 1024, whose low byte is 0. The recorded SLCE locks are ordinary locks and are saved. The independent T27 slice race was fixed in T28 (D-45). | Owner's call whether SLICES should survive a reload (a flag of our own beside the stored byte); on the unit: the keys' feel, the LED colours and the OLED (F-73). |

## 0.648-t29

| label | what | known so far | next step |
|---|---|---|---|
| O-18 | Long recording latency on the physical DN2 | The ColdFire and DSP use checked TDM. T29 shortens the first preview and opens the long editor during the scan. No verified alternative bus. | Time the owner's 40-second +Drive recording and check moving and looped cursors on the unit. |
| O-19 | **Resolved** · T29 full gate duration | The fresh T29 run took 20,226.2 seconds versus 45,598.7 seconds for T28. | [T29 results](../CHANGELOG-0.648-t29.md#verification-and-limits) |
| O-20 | **Resolved** · Previews louder than a track (Eugene, 2026-12-18) | Every preview (TRIM, +DRIVE, the slice editor) shares one level in `pvmix`; ep/rec lowered it 6 dB to int16 / 262144. On the unit (rec-6, Eugene 2026-12-18): "level sounds good". | The DT2's own preview level still not read. |
