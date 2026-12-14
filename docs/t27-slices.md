> Historical T27 design. T28 supersedes the queue and race described below. See [T28 slice ownership](t28-slice-ownership.md).

# 0.648-t27 · TRIG MODE SLICES (F-73)

Owner's request, 2026-12-13: implement the SLICES trig mode of the supplied changelog on top of T26, so that it works
like the Digitakt II's SLICES trig mode. The changelog marked its own notes as possibly wrong; each lead was checked
against the OS 1.11 code before use, and this note records what was found.

## What a player sees

| | behaviour |
|---|---|
| TRIG MODE (FUNC + UP/DOWN) | On a SLICE or GRID track the menu has a fifth entry, SLICES (stock's own string and icon). On any other track the menu has stock's four entries and the mode reads as TRACKS. |
| [TRIG 1]..[TRIG 16] | Slice (page × 16 + k) at the track's own pitch, its note and velocity as a KEYBOARD note. A key past the track's last slice plays nothing. GRID's count is its GRID setting (4, 8, 16, 32, 64); SLICE's is the sample's own slice count; SLICE with SAMP OFF has none. |
| [PAGE] | The next 16 slices, back to the first after the last page. A page past the slices (the count dropped) shows the first. |
| lights | Keys that hold a slice: blue, palette 49; keys past the last slice: dark. PAGE LEDs: 33 for the page shown, 10 for the other pages that hold slices, 2 for the rest. Stock's running light and recording marks are written first and win (stock's first-write rule), so only the playing track's step flashes over them. |
| LIVE RECORDING | Each key records a trig on the step stock's recorder chooses (its own quantization and microtiming), with an explicit SLCE lock of the key's slice. Overdubbing a step replaces its SLCE lock; the trig's other locks (SLEN, filter, ...) and the sound's own SLCE stay. Several keys in one step: the last one's slice. |
| other tracks | Unchanged. TRACKS, VELOCITIES, RETRIGS and PRESET POOL behave as stock. KEYBOARD (SLCE = NOTE) is untouched. |

## How it is built (controller only; DSP section 7 is T26's byte for byte)

Stock OS 1.11 already carries the fifth trig mode, value 1024: the menu string "SLICES", its icon, a key branch, a
PAGE branch and an LED branch exist, but the menu's list holds only {0, 1, 2, 3}, the mode setter refuses anything
above 3, and the key branch plays nothing useful. Eleven sites are patched (`src/dnfw/waverider/coldfire.py`, block
"0.648-t27"); every one is guarded by its stock bytes, and the C and stubs are `csrc/sampler/slice_mode.{c,S}`.

| site | stock | T27 |
|---|---|---|
| 0x400739e2, 0x40073a00, 0x40073a2a | the menu allocates and copies four entries; its loop ends at 4 | room for five; `slm_menu_copy` appends 1024 on a SLICE/GRID track; the loop ends at the entries copied |
| 0x4004908a | the mode getter reads settings+280 | 1024 reads as 1024 only on a SLICE/GRID track, else 0 (TRACKS) |
| 0x400490a2 | the setter refuses a mode above 3 | 1024 is let through |
| 0x400583cc | mode 1024's key: page × 16 + k + 1, played only if ≤ 1 | `slm_key`: the slice, or nothing past the last |
| 0x40057ea0 | the note's play, with a slice argument | a positive slice is queued (`slm_play`) and stock plays the note with −1, as every other caller passes |
| 0x40026c3e | the voice start in the audio ISR, after stock's lock applier | `slm_voice`: the oldest fresh queued slice of the voice's track, as a voice lock (the locked bit, the target and the smoother: the applier's own writes). A note carrying sequencer locks never takes one |
| 0x40058a86 | mode 1024's PAGE: page 0 | `slm_page`: the next page, wrapping |
| 0x400590cc | the LED pass's mode branch | `slm_leds` after stock's own writes |
| 0x40045394 | the live recorder's step call | then `slm_rec`: the oldest fresh queued slice of the track, stored with stock's own step-lock call on the step the recorder just used |

The queue holds eight entries {track, slice, frame}; an entry is fresh for 300 audio frames (0.2 s). Each function runs
only from its key, PAGE, menu, LED or voice site. In the UI loop only the LED pass calls in, and only while SLICES is
the mode on a slice track: 24 LED writes and a slice count read from RAM (no +Drive access). The voice hook returns
at once unless an entry is queued. No sample-bank, slot or project-format change.

## Evidence

- `scripts/emu_slice_mode.py`, gate step `slicemode` (G-79): 59 facts through the panel, the audio ISR's note-on
  frames and the sequencer, on GRID 16/8/64 and SLICE 20/5 and SAMP OFF, an FM track, and seven live-recording cases
  played back; two negative controls (the voice hook and the recorder hook each made a bare `rts`) must fail their
  facts. `test/test_t27_slicemode.py` pins the judge, the step's place in the gate and the eleven sites.
- MAIN OS against T26: inside stock's length only the eleven sites differ. In the appended area the MDUI chunk is
  byte-identical (only its load address moved, 0x46af5000 → 0x46af6000, since the C chunk grew by 4 KB of reserve);
  the C chunk is T26's code, then slice_mode's 1,956 bytes, then T26's rodata and data moved by 0x7a4 and 0x7a0, and
  every other differing word is an address into what moved, the version string or the rodata tail.
- Sections 2, 4, 5 and 8 are stock's; section 7 is T26's (`a4c85a74…`). Decoded transport 2,091,710 bytes of the
  2 MiB USB buffer: 5,442 bytes of headroom (T26: 6,553).

## Limits, recorded in OPEN.md (O-17)

- **The mode is not saved as SLICES.** Stock stores the trig mode in one byte; 1024's low byte is 0, so a project
  saved in SLICES reloads in TRACKS. Recorded SLCE locks are ordinary locks and are saved.
- **A same-track race.** A key's slice waits for the first voice its track starts that carries no sequencer locks.
  A sequenced trig on that track with no locks at all, starting in the same audio frame as the key's own note (or
  within 0.2 s of a key whose note started no voice), could take the key's slice; the key's note then plays the
  sound's SLCE. Trigs recorded in SLICES carry their SLCE lock, so they never take one.
- Not tested on the instrument: the feel of the keys, the LED colours on the panel, the OLED. The emulator's frames
  stand for the DSP's input; the audio itself is not rendered in this step (the slice → audio path is `grid-dsp` and
  `slice-length-dsp`).
