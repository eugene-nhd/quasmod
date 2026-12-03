# DN2mod v0.648

Changes since 0.646 on Digitone II. Stable v0.648 includes the fixes cleared in 0.648 T2 RC7.

## Slice editor

- The waveform stays visible while adjusting slice count or transient detection. Zoom and pan redraw faster, and slice boundaries have clear start and end arrows.
- **FUNC + RIGHT** adds a slice to the right or splits the current one if there’s no room. **FUNC + LEFT** deletes the selected slice and moves focus left when possible.
- Fixed **SLICE LEN** on pads and sequencer trigs. A length of 3 plays the selected slice plus the next two, stopping at the end of the sample. **GRID** can reach all 64 cells and plays across their boundaries without skipping or repeating audio.

## Samples and controls

- Sampler SRC pages gained stereo waveforms and machine-specific markers. Reduced encoder sensitivity, especially on **D/SAMP**, and fixed stereo import and playback.
- Restored sample multi-selection. Tap **YES** or **A** to mark a file and advance, or hold **A** to keep marking. Added **Auto Preview** when browsing.

## Sequencer and recording

- Fixed **PAGE + TRIG 1–8** changing pattern length while selecting pages to loop.
- Fixed held-trig parameter locks. Editing several trigs together now preserves the differences between their values.
- Fixed live knob recording overwriting earlier automation on the same lane.

## Effects and performance

- Restored the Monomachine **DTIM** pitch bend. Lengthening the delay bends repeats down and shortening it bends them up. **FUNC + DTIM** now snaps to eight tempo divisions.
- Added wet-signal polarity, filter cutoff and resonance to the new **Flt+Dly** layout.
- Fixed routed tracks hanging after Pattern Clear. Reduced DSP work in **ONESHOT**, **DENS** and Machinedrum engines.
