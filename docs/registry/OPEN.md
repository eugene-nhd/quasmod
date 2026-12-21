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
| O-20 | **Native stereo lanes for sample voices** (Option B, branch `ep/stereo`). | The wrapper stereo costs ~12.5-14 % of the frame a stereo voice over mono (runner, 2026-12-18); a native lane through the stock stages ~1.8 %, the reader ~6 % of it avoidable. Body order and calling convention traced. 1.0-t965 phase 1 (2026-12-20): R's lanes at the ends of Elektron's six audio stage loops (hooks at sw 0x1c946b, 0x1c9549, 0x1c99ea; the DT2's 32-lane loops' layout), those six call sites no longer wrapped: one stereo voice 94,911 -> 88,692 instructions a block [emulator]; sharc:stereo as its base (O-22). 1.0-t965 quick entry (2026-12-20): every per-voice stage call and the +4 dB hook find the voice in a 16-word table (VW) through the body's own voice pointer and jump with no ALU operation (~11 instructions for a voice with no slot, was 36); phase 1's stack MODIFYs made word-sized `(NW)` (they moved I7 by bytes); h5 redoes stock's COMP(R9, R11) (the runner dropped the partly known flag save and skipped the +4 dB loop): block 5, one stereo voice 95,043 -> 87,943, none 73,950 -> 70,439 [emulator]. Phase 2 (2026-12-20), where the code proves it: all seven parameter stages (3, 4, 19, 21, 23, 25, 27) copy L's words to R (COPY_R; complete write sets: every store traced, every unrun path walked through its jumps and store-free, 19's loop a fixed LCNTR = 4; 25's 'unrun store' at 0xb81794 is not an instruction) instead of R's call. Stages 1, 10..17 (note starts) and 35..37 (I5 = 0x254a60 + 4 v) through the quick entry. Pan loops paired multiplies with moves. One stereo voice 87,258 [emulator]; sharc:stereo's numbers unchanged by phase 2. O-22's fix (BODY_WORDS complete): 87,341, sharc:stereo 1 failing of 15. | sharc:stereo against the base after the runner fix; a unit build (t965). `notes/STEREO.md`. |
| O-21 | **Resolved (not needed)** · A home for the sample reader's coefficients off DDR | Tried in L1 for F-78: the emulator caught the stock handler (sw 0x1c26da..0x1c26e9) storing 32 records of 84 bytes over 0x2e5b48..0x2e65e8 (through a reply pointer the harness leaves unset), so they went back to DDR. t962 on the unit then showed DDR reads served by the DSP's data cache (341 fewer a block changed nothing), so moving them would gain little. L2 0x200d2000..0x200dc000 holds the VA's code since quasmod 1.0-t6 (f65e6226); not a candidate any more. | Open only: the pointer the stock handler should get in the harness, and whether a unit ever writes 0x2e5b48. |
| O-22 | **sharc:stereo's stereo runs played mono since t961** (found 2026-12-20) | A fresh runner starts inside t961's cut window (CUT_AGE < CUT_QUIET), where every stereo note plays mono, so the step compared mono with mono. Fixed in the step (CUT_AGE = CUT_QUIET at its first poke). With stereo really on, 7 checks fail on 7aaff4d5 and on phase 1 alike: R = L is not bit for bit mono in the track buffers (159 words, filter types 0 2 5; 0 on the comb's mono fallback) and the pan cases. Part explained (2026-12-20): in blocks with a stereo slot the runner skipped Elektron's +4 dB loop (h5's flag restore read a stale word: a partly known ASTATX is not stored), in every phase 1 run; fixed by h5 redoing stock's compare. With every flag save made exact in the runner the same 7 checks fail and the same words differ: the rest is not the runner. **Found and fixed (2026-12-20, stereo lane):** BODY_WORDS (the words the body itself writes into a table, copied L to R before R's calls) lacked table 2's 0x8 and table 5's 0x4..0x14, 0x1c, 0x24 (the envelope's words, sw 0x1c913c..0x1c914f): R's stage 0 read them as they were when its slot was claimed, so R's envelope drifted from L's while the parameters moved (0.4-10 % from R's second sample, block 3 on; filter types 1 and 4 also moved L by a few ulps through the mix). Every body store traced by the word it changes, 6 filter types (p4/o22g.py). Now R = L is bit for bit mono on every filter type and the retrigger, every table's R column equals L's every block, pan_voices_failing [] (base 8): sharc:stereo 1 failing of 15 (base 7) [emulator, build stereo-sp26]. Cost +83 instructions a block (one stereo voice 87,341). The one left, "gives its slot back when its sample ends", fails on the base too and is not a release bug: after the 64 frames track 0 keeps sounding (0.06 rising to 0.48 by block 39, identical to the mono run's: the stock chain's own output under the step's moving parameters), and the release rule (ST.TAIL, 0.648) holds a slot while either side still rings (p4/short.py). The check predates that rule. **Closed (2026-12-21, Eugene: rewrite the check):** the short run turns the volume (frame index 90) to 0 from block 4; the check asks for the slot in use while track 0 sounds (peak > 0.05), never freed while it sounds, and free at the last block (freed at block 7, the voice's post-chain output 0 from block 6; p4/short4.py). sharc:stereo PASS, 15 of 15, on stereo-sp27 (quasmod 1.0-t8 + this) [emulator]. | Closed. |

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
