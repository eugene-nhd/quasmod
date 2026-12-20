# DN2MK2-MNMFX v0.648-t29 — Complete changelog since v0.648-t14

**Digitone II · OS 1.11 · MNMFX test build** · December 14, 2026

**The owner confirmed that T29 works on a physical Digitone II.** The full emulator gate passed for the same firmware. T29 keeps the T28 DSP unchanged.

[Download T29 SysEx](https://github.com/marky1389/mnm-fx-and-routing-fork/raw/v0.648-t29/handover/DN2mod_v0.648-t29_MNMFX_OS1.11.syx) · [Gate receipt](https://github.com/marky1389/mnm-fx-and-routing-fork/blob/v0.648-t29/handover/DN2mod_v0.648-t29_MNMFX_OS1.11.syx.gate.json) · [Handover manifest](https://github.com/marky1389/mnm-fx-and-routing-fork/blob/v0.648-t29/handover/handover.json) · [Build locally](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t29/patcher)

T29 includes every change in [T28](https://github.com/marky1389/mnm-fx-and-routing-fork/releases/tag/v0.648-t28) and [T26](https://github.com/marky1389/mnm-fx-and-routing-fork/releases/tag/v0.648-t26). The complete history from T15 through T28 follows the T29 test results.

## T29 — Follow playback and start editing sooner

### Editing slices

Open EDIT SLICE POINTS on a SLICE track with TRIG MODE set to SLICES. Press a trig
key. A solid line over the waveform marks the current playback position. Dark pixels
on either side keep the line visible on loud passages. The display follows the newest
voice on the editor's track, maps the DSP position to the visible part of the sample
and hides it while outside that view. An idle or stale position draws nothing.
The display refreshes on the existing editor redraw tick.

Two keys that sound the same pitch can now select different slices in the editor.
Selection follows the accepted live SLCE lock. The note assignment, sequencer
and live-recording hooks are unchanged. FUNC + YES keeps its separate timed preview
while held. Changing an endpoint still takes the normal edit gesture.

### Loading from +Drive

* A project entry can appear before its frames reach the DSP. A requested browser
  preview for that item now uses the original +Drive source while the copy is pending.
  A long frame transfer can yield at a verified boundary and resume from that offset.
  An unpublished destination is reserved against preview allocation.
* The audition starts after 64 KiB of verified mono output, or the whole item if
  shorter. The old threshold was 128 KiB. Stereo still uses the existing downmix.
  The ten-second preview cap is unchanged.
* For audio larger than 960,000 bytes the editor can open after one successful
  16 KiB read. The background scan finishes the detailed picture. An available
  outline covers the initial view. A transient-based grid still waits for all
  the onset data. A completed long scan is reused only for a matching descriptor,
  with invalidation on writes and project changes.
* The scan combines frames only within a common waveform column, channel bin,
  energy window and overview group. Mono and stereo extrema and onset energy
  are checked against a scalar reference.

### Link and protected behavior

The existing checked TDM path carries 124 payload words per full ColdFire-to-SHARC
packet. T29 reduces work in the full-packet loop and spreads the slot sum over
the transfer. The slot sum advances only on a matching DSP reply. The fallback
for commands, routing, blank and short packets is retained. Both DSP checksums
and retransmission remain mandatory. See [the DN2 measurements](link-research.md).

No bus, clock, pin or DSP protocol change. No change to DSP section 7, DTIM,
Bank A, slot identities, parameter locks, boot or updater sections. A 40-second
48 kHz take is 3,840,000 bytes mono or 7,680,000 bytes stereo. The existing link
has a theoretical ceiling of 744,000 payload bytes per second at 1,500 periods
per second. The ideal full-copy floors are 5.16 and 10.32 seconds before storage,
status, verification or contention. A preview and an editable waveform can be
available earlier. These figures are calculations. Actual latency needs hardware.

### Gate

The WSL launcher's parallel mode shares a CPU and memory budget across independent
processes, including the children of wide tests. The three stereo runs keep separate
outputs and meet at their original comparator. Each emulator calibration has an
isolated directory. The opening routing tests count once when they pass in the
same invocation. Unit-only runs keep all their tests. The full launch uses a new
clone, fresh results and the original first-failure and clearance checks.

The editor test examines bitmap pixels and negative controls. The library test
checks an interrupted long transfer, replacement audition and byte identity after
resume. Position tests compare the firmware's integer conversion against an
independent 64-bit reference on CUDA when available, with a CPU implementation
for machines without CUDA. Instruction-accurate emulators still run on CPU.

### Verification and limits

- The owner confirmed that T29 works on a real Digitone II. Its 1,074,228-byte unpacked DSP program uses the expanded uploader introduced in T16. Section 7 matches T28 byte for byte.
- A fresh WSL Ubuntu run cleared this file with 126 passes, one data-only entry marked inapplicable, no failures and no reused results. The 607 routing and 2,487 other unit tests passed. The reset, startup display, DSP upload, SLICES overlap, sample transfer and recovery checks passed.
- The full gate took 5 h 37 min 6 s. T28 took 12 h 39 min 59 s on this bench. The reduction was 55.6%. The live progress display shows elapsed time and active jobs in the Windows bench launcher.
- On the same mono fixture, the ColdFire emulator executed 8.31% fewer instructions in a typical full-packet interrupt and 73.75% fewer for the first 64 KiB of waveform analysis. These figures describe processor work. Real +Drive loading times remain unmeasured.
- The 33-case FX timing report matches T28 byte for byte. No overruns or omitted voices were recorded. K8, KR6, XK7F, XR6F, XR6S and XR6M still reported dry effects. Some last-track energy readings were zero. Listen for silent returns under heavy load.
- The 1,024 T18 comparisons use the port as their reference. The original T17 and T18 chip captures were unavailable. Projects saved in SLICES still reopen in TRACKS with recorded locks intact.
- Both the code-only patcher and the Pyodide 0.27.7 worker reproduced this exact image. Select T29 under Test builds. The stable selection remains v0.648. The original gate record uses the bench filename ending in _checks_OS1.11.syx. The MNMFX copy has the same SHA-256.

| T29 artifact | Identity |
|---|---|
| Firmware | `DN2mod_v0.648-t29_MNMFX_OS1.11.syx` · 2,652,320 bytes |
| Firmware SHA-256 | `20e6e838e093ddceef81ebf2740290865de829c76b29d8f663acb53a36da8743` |
| Gated source | [b82b043a](https://github.com/marky1389/mnm-fx-and-routing-fork/commit/b82b043a1edbb0328885559c42822a348a67ed9a) |
| Patcher | `dnfw-v0.648-t29.zip` · 871,928 bytes |
| Patcher SHA-256 | `f6b41fa9d33e8a39ae561b208578d65e5f115432adbee44c1e0f7432c10bc8d8` |

### Further checks on the unit

Compare the same 40-second recording against T28 from a cold project and again
on reopen. Time +Drive selection to first sound, load to first editable endpoint
and load to fully playable audio separately. Check mono and stereo, rapid preview
replacement, transient and manual grids, deep zoom, PAGE changes, repeated notes,
simultaneous manual and sequencer trigs, held locks, transport and a busy FX chain.
Verify the cursor against the audible endpoint. Reopen the saved slice table and
check Bank A assignments.

---

## Included from T28

T28 booted and played normally on a real Digitone II. The next three sections document T27 and T28.

## T27 — Play and record slices

- Select a GRID or SLICE track. Hold **FUNC** and use **UP/DOWN** to select **SLICES** in TRIG MODE.
- **TRIG 1–16** play the corresponding slices at the track's note and pitch. Keys beyond the last slice stay silent. GRID uses its grid size. SLICE uses the selected sample's slices, with no keys active when SAMP is OFF.
- **PAGE** advances by 16 slices and wraps after the last page. If the available slices shrink below the current page, the keys return to the first page.
- Available slice keys light blue. The page lights distinguish the current page from other available pages. The track flash and recording indicators keep their usual priority.
- **Live recording** writes a SLCE lock to the step selected by the recorder. Overdubbing replaces that slice and preserves other locks. If you play several keys on one step, the last slice wins.
- Other machine types use TRACKS behavior. KEYBOARD with SLCE set to NOTE is unchanged.

## T28 — Keep the slice with its key

- A same-track sequencer trig without locks could take a slice intended for a manual key. Each key now carries its own slice through voice allocation and recording, regardless of which event reaches the voice first.
- Removed the 0.2-second queue. A key that starts no voice cannot leave a slice for the next note. Rapid keys and unison voices retain their own selections.
- Stock voice allocation still applies. A held key can take priority over a sequenced note of the same pitch. SLICES does not add polyphony.
- The controller changes leave the DSP, Monomachine DTIM behavior, FX envelopes, routing and Bank A mapping unchanged. No new work runs on every UI loop.

## T28 verification and limits

- The fresh T28 emulator gate returned **CLEARED TO FLASH** for the exact SHA-256 below. It recorded 126 passes, one data-only N/A, zero failures and no reused results. It ran 3,079 unit tests and verified boot from reset, DSP upload and unpacking.
- All 65 SLICES checks passed. The gate caught both deliberately disabled hooks. The overlap tests cover both event orders on GRID and SLICE.
- The 33 FX timing cases recorded no frame overruns. Six heavy-load cases recorded dry FX events, and some final tracks measured zero energy. Audible returns under those loads still need hardware checks.
- Saving a project in SLICES still reopens it in TRACKS. Recorded SLCE locks are retained.
- The code-only patcher ZIP and the Pyodide worker both rebuilt the cleared image byte-for-byte. The [patcher](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t28/patcher) lists T28 under Test builds. The stable selection remains v0.648.

| File or reference | Value |
|---|---|
| Firmware | `DN2mod_v0.648-t28_MNMFX_OS1.11.syx` · 2,650,528 bytes |
| Firmware SHA-256 | `97aa5e383f7e25459e36ad5873bf1b896a5ed396207c808f5d864eb00e8401f2` |
| Gated source | [e997022d](https://github.com/marky1389/mnm-fx-and-routing-fork/commit/e997022dd00635f0d1290454602b925baad7f5be) |
| Patcher | `dnfw-v0.648-t28.zip` · 870,267 bytes |
| Patcher SHA-256 | `15dc5113d18db0ef133648ef7d367ffd6d724de29e46d3425440cbb6afa2e692` |

The original receipt records the bench filename ending in `_checks_OS1.11.syx`. The handover uses the MNMFX filename. Both files have the same firmware SHA-256.

---

## Included from T26

The following sections preserve the changes, encoder settings, report review and measurements from [the complete T26 release](https://github.com/marky1389/mnm-fx-and-routing-fork/releases/tag/v0.648-t26). The [T14 to T26 comparison](https://github.com/marky1389/mnm-fx-and-routing-fork/compare/v0.648-t14...v0.648-t26) covers 25 commits across 138 files. Test counts, firmware hashes and patcher details below refer to T26. The T29 results and downloads are at the top of this page.

## What changed for players in T15 through T26

- **Five new Monomachine instruments** bring the MnM instrument count from 8 to 13. GND-SIN, GND-NOIS, SWAVE-SAW, SWAVE-PULS and SWAVE-ENS are available in MACHINE SEL.
- **MnM Dynamix** is available in the FLTR slot on instrument and FX tracks. **Standalone MnM Delay** returns with EQ frequency, EQ gain and sample-rate reduction. DTIM keeps its chromatic response and the characteristic sample changes when swept in either direction.
- **Placed FX trigs now control the receiving track’s AMP envelope.** Unsequenced FX tracks still pass incoming audio immediately. Turning LEVEL/DATA on FX SRC adjusts the track level, and a single meter leaves the routing display legible.
- **Held parameter locks follow the encoder more closely.** The fixes cover stationary turns, existing locks, WOFS travel, rapid sample-direction changes and playback of recorded sample selections on all six DT2 engines.
- **SLICE and GRID start on slice 1** with SLCE set to NOTE. Large +Drive folders open with much less controller work. Sample Bank A retains its original layout.
- **Heavy projects have more protection against dropouts.** Changes cover effect scheduling, held synth voices, sample retriggers, routed audio and loud effect sends. In extreme loads the scheduler can still leave an effect dry for a block.

**T26 verification.** The complete T26 emulator gate passed from a fresh start. The owner also reported that T26 ran on their Digitone II. No encoder-latency measurement was performed for T26. The [16-report review](#status-of-the-16-original-reports) identifies the remaining issues.

## Changes by revision

### T15 — Protect the audio deadline under heavy FX load

- Fixed a timing problem where stock voices and note starts could leave too little time for a long FX chain. The old FX allowance was measured from the start of effects processing, even when that start came late.
- The scheduler now records the previous frame’s spare time, including negative values after an overrun. It caps the FX allowance using the previous FX cost, spare time, a **1/16-frame reserve** and any delay in starting the current effects pass. It retains the previous rule when timing data is unavailable.
- If time runs short, the last effects in processing order can pass audio dry for that block. This protects the frame deadline without retuning the voices or effects. See the [load measurements](#load-measurements) for the trade-off.

### T16 — MnM Dynamix and DSP startup capacity

- Added **MNM DYNAMIX** (`FX DYNX`) to the FLTR list. The Monomachine dynamics processor can run on an instrument or on a routed FX track. It has its own input gain, detector, attack, release, threshold, ratio, makeup gain, RMS time and dry/wet mix. The second page has no additional controls.
- The two channels share a detector and gain reduction. The detector follows the louder squared input. Both wet and dry paths receive INP, with unity input at 64. RAT ranges from 1:1 at 0 to approximately 85:1 at 127. Gain rises from zero at the release rate on initialization.
- Preserved the original detector quantization and gain steps. The signal path uses floating point with the timing coefficients adjusted from 44.1 to 48 kHz. State is kept per track, bounded and checked. If the startup tables are unavailable the track stays dry.
- Added the effect to saved filter selection, page labels, defaults, dispatch and TRACK ROUTING CPU accounting. Both timing checks budget 10,200 cycles per track against 8,101 measured. Tests cover two, six and eight Dynamix tracks, an eight-track chain alongside four FM Tone tracks, and Filter → Dynamix → Reverb.
- Doubled the temporary **unpacked DSP program buffer from 1 MiB to 2 MiB**. The uploader and size check agree, the added upper half is cleared before freeing, and preflight reads the actual uploader limit. Boot tests check the uploaded bytes and heap. The stored-program limit and sample capacity are unchanged.

### T17 — Five new MnM instruments, artwork, slice keys and sustained voices

| Instrument | Sound and controls |
|---|---|
| **GND-SIN** | Interpolated sine oscillator with TUNE on H. |
| **GND-NOIS** | Two independent noise streams. RED moves from white through pink to red/brown noise. ST changes the balance heard on the mono voice. The original right-only STON control is hidden. |
| **SWAVE-SAW** | A central saw with two detuned pairs. UNIL and UNIW set unison level and width. UNIX controls the outer pair. SUBX adds the square sub and SUB1/SUB2 add sine subs one and two octaves down. |
| **SWAVE-PULS** | Three pulse oscillators, unison controls, two sine subs, pulse width, triangle modulation and a PWRS switch to restart the modulation on a note. |
| **SWAVE-ENS** | Four chord voices with three selectable pitches, waveform and pulse width. CHRL and CHRW control the active ensemble chorus. The mono voice takes the left output. The existing DENS machine retains its previous behavior. |

- Added machine types 22–26 after FX, with names, parameter pages, long labels, startup values, pitch choices and switches. The new selectors reuse existing choice strings so earlier machines keep their table positions.
- Added a **ghost** in place of the italic FX icon and a **SuperWave** logo for the three SWAVE machines. Refined the ghost’s centering and pupils, and the spacing and waveform of the SuperWave artwork. T18 completed the GND icons.
- Fixed the keyboard offset on **SLICE and GRID** with **SLCE = NOTE**. Previously adding a fifth slice could move slice 1 from C to C♯. Starting at TRIG 9, each semitone advances one slice and wraps after the last.
  - With 1–13 slices the first key plays slice 1 in every octave.
  - With 14–64 slices the middle octave starts at slice 1. Each octave moves forward or back by 12 slices, keeping all 64 reachable.
  - The keyboard sends the nearest valid note that plays the intended slice. Recording and replay select the same slice. Existing sequencer notes, manual slice selection and the DSP note-to-slice rule stay intact.
- Reduced avoidable loss of held MnM voices when other tracks start notes. After three consecutive unchanged renders, the scheduler can estimate sustained work from **1.5 times the larger of the last two costs**, subject to the existing limits. Looking at two blocks accounts for occasional cheap sample-rate conversion blocks. A note, control or machine change, a skipped block or a reset restores the conservative estimate.
- Ported the new oscillators to the instrument’s native DSP path with integer arithmetic, guarded table indices and explicit carry handling. Corrected an ambiguous short instruction encoding and spaced branch instructions safely. Loaded the SWAVE kernel at startup with a recovery copy if missing. ENS holds the chorus return closed for the first 64 blocks so old delay memory cannot bleed through.
- Kept the extended dispatch checks out of most existing voices’ paths. Expanded the PERC DSP code area from 144 to 152 KiB and the page renderer by 4 KiB. Added top-note, heavy-control, repeated-note, held-note and overload checks.

### T18 — Standalone MnM Delay, parameter locks and GND icons

- Restored **MnM Delay** after MnM Reverb in the effects list. The separate legacy MnM Filter and Flt+Dly v1 entries remain unlisted. The current MnM F+D is still available.
- Added **EQF** on F, **EQG** on G and **SRR** on page 2 A. Parameter locks, LFOs and the modulation matrix can target all three. The processing order is **INP → EQ → SRR → delay**.
- The starting EQG of 64 gives approximately +0.9 dB at the center frequency. **EQG 63 is flat.** SRR 0 retains the Monomachine’s two-sample latency. The EQ and resampling rates are adjusted for 48 kHz.
- Bounded the EQ state and resampler phase, added recovery from invalid values and protected buffer reads. If reducing SRR would read stale data, the resampler holds the oldest valid value for one block. Missing startup tables bypass only the new EQ and SRR stages.
- Put the new processing in a separate DSP code section. Its extra work raises the per-delay routing estimate from 15,000 to 21,000 cycles. **About nine standalone MnM Delays fit in the routing budget, down from thirteen.** Mixed chains depend on their combined cost. The total track count is unchanged.
- **Fixed two held-lock errors.** Existing locks were looked up with the step and parameter reversed. Tiny turns could also move a lock even when the scaled live value had stayed still. Lookup now uses the intended lock, and a zero scaled change leaves it in place. Creating a first lock keeps its original behavior.
- Corrected MACHINE SEL so GND-SIN and GND-NOIS show the Monomachine logo.

### T19 — Placed FX trigs, FM timing and browser caching

- Extended the earlier reverb-specific trigger handling across **routed FX receivers**. Place a note trig on the **receiving FX track** to have its stock AMP ADSR shape incoming audio before it enters the effect. With no receiver trig the route opens automatically.
- The first attack is honored immediately. Decay, sustain, gate-off, release, silence after release and retriggering persist across blocks and voice reassignment. Notes on a source track do not reopen a closed receiver. Audio already in a delay or reverb can ring out.
- Unrouting, changing the effect or performing a hard stop clears the remembered assignment. The state is tracked independently for each receiver. Ordinary instrument destinations do not latch. Ring Mod keeps its separate processing pass.
- Raised **VO-6** startup and changed-control allowance from 60,000 to 144,000 cycles after heavy settings exceeded the previous estimate. A settled voice can still use its recent render costs.
- Reduced the running allowance for an already active, matching **FM+DYN** voice to 30,000 cycles. New, inactive, mismatched or pending slots retain 53,400. The higher recent-cost estimate still takes precedence. FM+DYN here is the synth engine, distinct from the Dynamix effect.
- Cached +Drive folder rows by parent directory and library revision. Repeated draws avoid walking 128 folders. Empty selections skip unnecessary mark searches. Added sparse-library, legal sample-lock range and startup checksum bounds tests.

### T20 — Sample retriggers and faster routing

- Added a faster forward **mono PCM16** reader. At zero starting phase with a complete buffer it reuses the same six PCM taps across eligible phases at steps of 1, ½, ¼ and ⅛. Each retrigger computes its own 64 internal ticks at 96 kHz.
- Kept the existing reader for stereo, reverse, arbitrary tuning, boundary reads and other unsupported cases. Tap order, signed conversion, rounding, decimation, sample rate and note fades are preserved.
- Moved all 16 temporary 32-sample FX feeds from external memory into faster local L1 memory. A destination still receives its feed on the next block. Single-owner tracks skip a redundant voice scan. Multiple contributors retain their summing path. Silent blocks reuse the existing output check.
- Addressed six dry-effect decisions near the second ONESHOT note in the eight-delay plus four-FM stress case. The gate now checks for skipped voices, dry effects and output differences between timed and untimed playback in that case, in addition to checking the deadline. Startup counters are reported separately.

### T21 — Restore LEVEL/DATA on FX SRC

- Fixed an empty FX SRC control map that left the ninth encoder disconnected even though AMP could change the level. LEVEL/DATA now targets native **Track Level** on the first FX SRC page.
- A–H remain inactive on the routing display. Invalid pages retain the empty mapping. The AMP page and level curve are unchanged.
- Verified movement in both directions, **100 → 92 → 102**, at the display and active voice. T26 separately fixes the overlapping meter.

### T22 — +Drive indexing, WOFS travel and recorded sample locks

- Built a sorted folder index while validating the +Drive library. Up to 16,384 entries across 128 folders use the existing 32 KiB list. Each folder occupies a contiguous range, and opening a selected item uses binary search.
- Cached the marked total, last marked item and counts for direct and nested folders. Selection or library changes invalidate the cached values. File order, picker semantics and storage layout are preserved.
- In four full-library controller-emulator cases, the worst measured folder switch fell from **2,401,130 to 2,289 instructions**. Building the index increased full refresh work by about 0.53%. These figures exclude physical storage and screen latency.
- Matched plain **H / WOFS** travel on the main MnM FILT and current F+D pages, live and with a trig held. The controller uses three counts per unit with a signed remainder. Partial movement survives pauses and cancels on reversal. The previous acceleration and midpoint pause could produce different endpoints.
- A kit, track, filter or first-held-step change resets the remainder, as does turning A–G. Pushed turns, FUNC, the alternate page, modulation curve and cutoff ceiling retain their existing behavior. From 64, turns of +8, −16 and +8 counts settled at **67 → 61 → 64** in both modes.
- Added recording and replay checks across all six DT2 machines. The checks recorded SAMP values 7 and 11, changed the base to 5, then verified both steps before and after the firmware rebuilt the lock records in memory. Physical project save/reload remains untested.

### T23 — Faster sample selection, reversals and drawer redraw

- On sampler SRC, service pending **encoder D** movement between normal panel scans. This reduces lost turns when direction reverses while a previous count is still pending. Normal scans continue for every channel. Other tracks, pushed turns, FUNC and screens with their own controls retain the stock timing.
- The first turn opens the sample drawer at the current value. Existing four-count slot travel, reversal handling, idle threshold and lock writes remain. Two direction changes inside one panel tick can still encounter the original input limitation.
- Reduced work when checking the active screen and drawing the selection highlight. The highlight clips once and inverts only the covered display words, including the partially visible sixth row. Pixel comparisons matched across 60 regions and 18 drawer draws.
- Checked **ONESHOT, WERP, STRETCH, REPITCH, GRID and SLICE** using a continuous sequence of direction changes. All 120 live/held position pairs matched across 240 input groups. Editing a held step left the base sample intact.
- **Bank A remains protected** with OFF, 123 ordinary slots and four recorder slots. No sample migration, renumbering or disk-format change.

### T24 — Prevent loud FX sends from losing a whole block

- Fixed a routed-audio dropout where a single valid peak above the receiver’s input range could cause the entire 32-sample feed to be discarded, even with processing time left.
- All sources are summed first, preserving cancellation. If a valid FX feed exceeds the limit, one proportional gain reduction brings the whole block into range. In-range audio and ordinary voice destinations are unchanged. Corrupt or non-finite values still reach the existing rejection check.
- This can change gain at block boundaries. Very high boost can still saturate the effect itself. The change does not compensate for the separate Track OVERDRIVE volume report.

| ONESHOT → eight MnM Delays, plus four FM Tone tracks | Received on T23 | Received on T24 |
|---|---:|---:|
| EQG 63 / INP 64 | 368/368 | 368/368 |
| EQG 71 / INP 72 | 364/368 | 368/368 |
| EQG 127 / INP 127 | 254/368 | 368/368 |

The neutral 48-block passage matched exactly. At maximum boost the previous silent return became active, although about 78% of the final samples reached the output limit. The separate 96-block test counts actual receiver deliveries, excluding feeds still queued at the end. A shorter test verifies a nonzero stereo return independently of timing.

### T25 — Prevent unexpected sample-reader address wrap

- Fixed a potential circular-addressing error in the optimized reader. Registers I0 and I3 could inherit circular buffer lengths from the caller. Fixed offsets now read the PCM taps and six coefficients, and the coefficient row advances explicitly by 24 bytes. The decimator register is preserved.
- The ordinary reader, arithmetic, pitch, trigger handling and envelopes are unchanged. The addressing hazard was confirmed in the generated code. No specific audible hardware fault was attributed to it.
- At the four supported rates, all 2,048 values from 32 complete batches matched the ordinary reader. All 16 short buffers fell back without changing output. A separate assembled-DSP comparison matched output and state across 26 cases and 248 voice blocks.
- Reversed SNARE, GRID and looping HAT renders matched T24 byte for byte. One mixed workload cost 161 extra instructions per block, approximately 0.11%. Added historical assembly checks and changed how the gate handles failures and missing references.

### T26 — Fix the FX SRC meter covering the routing badge

- Removed the second, stock meter from the custom FX SRC display. **One LEV meter** moves when LEVEL/DATA turns. The track number, octave, FX marker and FX → THRU labels remain visible. The stock meter still appears on the fallback screen.
- Compared track 1 routed to FX track 2 at rest, after turning down and after turning up. Only columns 0–18 and rows 40–63 changed. All 13 display and voice-level readings per build matched T25. The gate now checks badge pixels and meter height as the encoder turns.
- Only the controller image section changed from T25. The DSP, boot and updater sections match T25 byte for byte.

## Encoder reference and starting values

Each cell shows the parameter and its initial value. A dash marks an unused control. The instruments use SRC. Dynamix and Delay use FLTR.

| Machine | A | B | C | D | E | F | G | H |
|---|---|---|---|---|---|---|---|---|
| GND-SIN | — | — | — | — | — | — | — | TUNE 64 |
| GND-NOIS | ST 0 | RED 0 | — | — | — | — | — | TUNE 64 |
| SWAVE-SAW | UNIL 0 | UNIW 0 | UNIX 0 | — | SUBX 0 | SUB1 0 | SUB2 0 | TUNE 64 |
| SWAVE-PULS | UNIL 0 | UNIW 0 | SUB1 0 | SUB2 0 | PW 64 | PWAD 0 | PWRS OFF | TUNE 64 |
| SWAVE-ENS | PCH2 63 | PCH3 63 | PCH4 63 | WAVE 0 | PW 64 | CHRL 0 | CHRW 127 | TUNE 64 |
| MnM Dynamix | ATK 64 | REL 64 | THRS 64 | MIX 127 | RAT 0 | GAIN 0 | RMS 0 | INP 64 |
| MnM Delay 1 | DTIM 64 | DSND 32 | DFB 28 | DBAS 0 | DWID 127 | EQF 64 | EQG 64 | INP 64 |
| MnM Delay 2 | SRR 0 | — | — | — | — | — | — | — |

## Status of the 16 original reports

The status column distinguishes changes made to the firmware from earlier investigations and results on the T26 emulator bench. An earlier development measurement is identified where the exact test was not repeated for T26.

| # | Report | Status and evidence |
|---:|---|---|
| 1 | FX ADSR on placed trigs | **Fixed in the tested path.** T19 gives the receiving FX track control of its own envelope. T26 passed 22 assembled-DSP checks covering routing, both processing lanes, gate-off, retrigger and reset. |
| 2 | Routed volume loss | **Partially addressed.** T19 corrected receiver envelope handling and T24 prevented loud transfers from disappearing. Relative loudness across machines still needs listening tests. |
| 3 | Uneven MnM instrument levels | **Open.** The existing machine levels were retained. No global normalization was applied. |
| 4 | Parameter locks and DT2 sample selection | **Passed on the bench.** T18 fixed existing-lock lookup and stationary movement. T22–T23 covered recorded locks and all 120 live/held sample position pairs. Physical project save and reload remains unverified. |
| 5 | LEVEL/DATA on FX SRC | **Fixed.** T21 restored track level. T26 removed the overlapping meter. Both directions reached the active voice and A–H stayed idle. |
| 6 | Overruns and dropouts | **Improved, with limits.** T26 recorded zero frame overruns and zero omitted voices during the 33 measured FX playback cases. Six cases still had dry-effect decisions. Some timing fixtures had no signal at the final track. |
| 7 | WOFS travel | **Fixed in the measured cases.** Live and held-step endpoints matched in both directions on the main FILT and F+D pages at both tested rates. |
| 8 | Track OVERDRIVE volume loss | **Reproduced and open.** At 32, the development sweep measured a 0.60–0.70 dB RMS reduction on FM and 1.00–1.41 dB on ONESHOT. The stock FM comparison showed the same loss at volume 110. No gain correction was applied. |
| 9 | Track 1 affects Dynamix on track 12 | **Unreproduced.** In five 24-block cases, shared sends changed the bus and mix. Only direct routing changed the measured Dynamix input, output and state. The original pattern remains untested. |
| 10 | ONESHOT → Filter → Reverb artifacts | **Open.** T23 and T24 delivered 188/188 transfers across 96 blocks with identical audio. A fault present in both builds would survive that comparison. |
| 11 | Unwanted note when clearing a stopped pattern | **Unreproduced.** In the corrected T24 setup, 15 controller checks passed. Clear and undo kept transport stopped. A deliberately played control note was detected. |
| 12 | Low EQF accuracy | **Known difference.** A development comparison at EQF 0 and EQG 127 measured a −28.10 dBFS RMS residual. The existing coefficients were retained. |
| 13 | Filter resonance | **Open accuracy question.** The fitted 48 kHz response is retained. Exact agreement with the Monomachine has not been established. |
| 14 | Very quiet Dynamix residual | **Within the tested limits.** The 180-case reference suite passed. One earlier quiet residual measured −107.2 dBFS RMS. The floating-point port has measurable differences at very low levels. |
| 15 | VO-6 timing | **Allowance corrected.** T19 increased the estimate for new and changing voices. The earlier T20 cases retained at least 17,427 cycles. Maximum hardware polyphony remains unmeasured. |
| 16 | Write at `0x46D2C000` | **Identified as expected.** This is the first checksum in a reserved 128-entry controller mirror. Start, spacing and end are covered by a regression check. No out-of-range write was demonstrated. |

## T26 load measurements

The comparable six-reverb passages below each use an ONESHOT source over 96 blocks. Peak is the largest measured fraction of the available frame time. A dry decision is one effect left unprocessed for one block. Several effects can run dry during the same block.

| Additional tracks with six chained reverbs | T14 peak | T14 overruns | T26 peak | T26 overruns | T26 dry decisions |
|---|---:|---:|---:|---:|---:|
| Six FM Tone | 103.6% | 93 | 94.7% | 0 | 188 |
| Six WERP | 107.4% | 68 | 92.4% | 0 | 5 |
| Three FM Tone and three WERP | 105.0% | 68 | 95.1% | 0 | 74 |

Three other cases recorded dry decisions. Eight chained MnM F+D effects recorded one, six chained reverbs recorded one, and seven MnM F+D effects with five FM Tone tracks recorded 94. Across all 33 measured FX cases, six recorded a total of 363 dry decisions. The playback counters exclude initial warm-up.

In the ONESHOT → eight MnM Delays plus four FM Tone case, T26 peaked at **91.6%** with **zero** dry decisions, omitted voices, overruns or differing playback blocks. Both clock modes delivered **752/752** transfers. The separate 16-block native return check received **112/112** transfers and had six active blocks on both channels. Some other timing fixtures measured silence on their final track. The timing results alone cannot guarantee audible or dropout-free operation on hardware.

## DSP fidelity and compatibility

- **DTIM remains protected.** Its pitch behavior, irregular sample changes, timing, feedback and knob response were preserved. The delay core matched GitHub v0.648 in **38/38 scenarios**, including output, delay memory and state. The controller suite also covers fine turns, note divisions, microtimed locks and sequenced playback. The new EQ and SRR ahead of standalone MnM Delay can change what enters that core.
- **Native execution.** On Digitone II, the ColdFire controller and SHARC+ audio processors run native code. The Monomachine additions are ports of its DSP algorithms. The desktop bench uses processor emulators to exercise those programs. Fidelity varies by machine and by processing stage.
- **GND and SWAVE.** The earlier T17 work reported exact matches against 468 Monomachine DSP emulator cases, comprising 43 SIN, 67 NOIS, 103 SAW, 117 PULS, 114 ENS and 24 chorus cases. The T26 assembled SWAVE suite also matched its model across 16 checks, including maximum pitch, moving controls, retriggers and kernel recovery.
- **Dynamix.** The integer reference matched the original DSP emulator’s output and state for 180 cases and 55,800 blocks. At 44.1 kHz, the floating-point port met its limits across those cases with a median signal-to-difference ratio of 110.03 dB and a lowest result of 44.87 dB on quiet input.
- **Delay EQ and SRR.** The earlier T18 comparison used 227 EQ cases and 160 SRR cases. Its EQ comparison above 7 Hz measured worst residuals of −48.8 dB RMS from EQF 32 upward and −29.5 dB RMS below 32, before reference clipping. SRR differed by up to 0.0000012 of full scale outside the stale-read exception. The separate low-EQF development result appears in report 12.
- **T26 reference coverage.** The eight original GND, SWAVE and delay reference files were unavailable on the replacement bench. T26 compared **1,024 deterministic cases and 434,176 output words** against the T18 port, including 160 GND, 416 SWAVE and 448 EQ/SRR cases. These tests check for changes since T18. They cannot independently establish agreement with the original Monomachine DSP.
- **Existing features carried forward.** SAMP live recording, PLAY locks, the earlier routed-click fix, bipolar D CUT, the original sample encoder gearing, routing highlights and page dots already existed at T14. The later work added fixes and test coverage around them. No new Machinedrum engine or broad retuning of the existing machines is part of this update.

## Gate, build and release changes through T26

### Test process

- **T15–T18** added adverse-load projects, voice-cost checks, new-machine startup and reference comparisons, slice-key tests, DSP upload checks and hardware-rule coverage for the additional effect code. The initial T18 gate had two test failures. The machine sweep lacked the five new sets of start values and assumed FX was on track 1. A long stress-test filename prevented the heaviest SWAVE check from running. Both scripts were corrected and rerun on the same T18 image.
- **T19–T23** introduced bounded parallel execution for independent DTIM, SHARC and ColdFire work. Longer delay comparisons can start first. Independent browser tests can overlap. Job counts respect memory and CPU limits, exclusive work remains isolated and reports retain their original order. Completed detent tests remove their queue hooks and stop their watchdogs, preventing retained guests and false idle warnings.
- **T24** added actual receiver-transfer counts, a separate native stereo return test and checks for cancellation, signs, destination masks and invalid data. The replacement Ubuntu bench isolates its launch settings from development overrides.
- **T25** added reconstructed historical assembly comparisons and a selectable stop-on-first-failure mode covering routing, unit tests and parallel scheduling. The launcher checks imports and reference inputs before the long run. The T26 run used the stop-on-failure setting and rejected reused results.
- **T26** added OLED pixel and meter checks during LEVEL turns. The full run also covered 31 lock-travel controls, 65 sample PLAY and panel checks, 59 live-recording and keyboard cases, and all six sampler engines.

### Final T26 result

| Check | Result |
|---|---|
| Fresh full gate | **125 passed, 0 failed, 1 N/A** on December 13, 2026. The N/A entry contains startup DSP data tables with no executable code. No previous results were reused. |
| Runtime | 12 h 7 min 19 s on the Windows WSL Ubuntu bench. |
| Unit tests | 3,059 passed. |
| Startup | Emulator booted from reset and drew the UI without a fault. MACHINE SEL and power-on with the added machines were exercised. |
| DSP and controller | 13 SHARC suites passed, including stock types 0–4 matching stock bit for bit. The hardware-rule check examined 51,534 instructions in 38 ranges. |
| Protected code | Preflight verified the bootstrap, updater, metadata and Outbox. The check found no changes to the 1,907 traced Overbridge instructions. |
| SysEx transport | 20,699 packets checked, including checksum verification and 11 deliberately damaged inputs. Decoded payload of 2,090,599 bytes left 6,553 bytes of transport headroom. |

The automated verdict was **`CLEARED TO FLASH`** for the T26 SHA-256 below. The owner's boot and playback reports leave detailed encoder response, physical save/reload, listening comparisons and sustained heavy FX use open for testing.

### T26 patcher and source

- Registered **v0.648-t26 MNMFX (TEST)** under **Test builds** in the [fork patcher](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t26/patcher). The stable default remains v0.648.
- The code-only patcher uses the builder’s own **Digitone II OS 1.11**, **Digitakt II OS 1.17**, **Machinedrum UW OS 1.63** and **Monomachine SFX-6/60 OS 1.32B** files. The direct source build, isolated ZIP build and Pyodide 0.27.7 worker all produced the same firmware bytes.
- Updated the release index, README, feature registry, glossary, load notes and patcher listing. Corrected the T14 release name and its routing, D CUT and DTIM notes. Excluded the previous handover folder from generated source archives. The T26 release package contained no vendor OS image, generated firmware or private bench captures.

| Artifact | Identity |
|---|---|
| Baseline | [v0.648-t14 · 0191412a](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t14) |
| Gated firmware source | [35860457](https://github.com/marky1389/mnm-fx-and-routing-fork/commit/358604578746bbc799c1a1514a43f24122881f63) |
| Release tag | [v0.648-t26 · fbcb8876](https://github.com/marky1389/mnm-fx-and-routing-fork/tree/v0.648-t26) |
| Generated firmware | `DN2mod_v0.648-t26_MNMFX_OS1.11.syx` · 2,649,504 bytes |
| Firmware SHA-256 | `d8bbcde8f4b983793381cbd332eacdef0387fb21fcb325c6430402a261bc8e2e` |
| Patcher archive | `dnfw-v0.648-t26.zip` · 868,505 bytes |
| Patcher SHA-256 | `963b2b350ba8c827fbaf981a0cfbe6a7f873f171ee88e4d5027d2bfa3f6616cb` |
