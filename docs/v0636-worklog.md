# v0.636 worklog (owner's round of 2026-11-21 05:23)

Read this first after a context reset. Branch `v0636` from tag v0.635 (44bc13d).

## The requests, with the owner's answers (05:38)

1. Start-up: every button light (not only the trigs) pulses with the logo.
2. FUNC + SYN opens MACHINE SEL on the instrument (SYN) column, never FLTR.
3. LOAD TO PROJECT loads every selected sample. Cause found: `LPQ 16` in csrc/sampler/link.c
   (smp_lib_load refuses past 16 queued).
4. FUNC + YES previews the highlighted sample while selecting samples (the DT2's +Drive browser:
   FUNC + YES previews about 10 s; RIGHT opens SAMPLE ACTION). Ours: FUNC + YES marks (v0.29).
5. Holding a trig and turning D (SAMP, a p-lock) on the Digitakt sample machines opens the sample
   list, as a plain turn does (owner: "holding down a trig on the Digitone ... sample selection,
   as it's on a Digitakt Instrument").
6. DPRO-BBOX: a new instrument from the MnM firmware (manual: 24 percussive 12-bit sounds over two
   octaves from C-3, repeated with pitch; PTCH START RTRG RTIM ...), with AMP/FILT/EFX pages. The
   owner's 49 "MonoDrums NNN.aif" are at /home/claude/work/in/mnmdrums/x/ if the firmware lacks them.
7. Stereo sample import working with de-pattern.github.io/dn2mk2 ("keep stereo").
8. Chorus: FB at 100 % should sound like 120 % (match the MnM); lower CPU.
9. Indicators: the page box on our pages (owner: "missing an indicator for when a track is on the
   filter menu"); the track transpose and keyboard octave indicators on the MnM/MD-layout pages,
   "tiny and subtle", no overlap, as stock places them (handoff 0.58: "moved the signed octave
   indicator clear of SMP").
10. The overrun click: find and remove.
11. Effects: WDTH 100 % and TRIG ON whenever an effect is chosen.
12. Effects' pages as the MnM's (no TYPE; the MnM: CHORUS DEL DEP SPD MIX FB WID LP, FLANGER DEL DEP
    SPD MIX FB WID, PHASER CNTR DEP SPD MIX FB WID, RINGMOD WAVE EXT MIX, REVERB DEC DAMP GATE MIX
    HP LP), rebuilt from the MnM's DSP.
13. MnM instruments (and MACHINEDRUM, owner: yes, all three): pressing SYN again cycles to AMP, FILT
    and EFX pages as the MnM draws them, with the MnM's chain behind them (filter envelope
    especially). Plan from dn2mod-final-round-plan.md: the 24 controls take over the DN2's own
    AMP/FLTR/FX records on such a track.
14. Every source of overruns/lag; LFO stress (high rate/depth) on every new instrument/effect.
15. FX page 2 on the DN2's FX page: one OTT knob (3-band up/down compression), rest empty.
16. (05:40) DDRW: TIME must work, interpolating between the waves (MnM manual: TIME is the glide
    time when a waveform is changed; 0 instant). Handoff 0.59/0.60 made it per-voice and tempo-
    dependent, matching the MnM over 34,688 BPM/TIME pairs (its patch: Development/0.57-to-reviewed-
    0.61.patch, `_tempo_ddrw`, TIME reciprocal words at MnM X:0x144C49 read by P:0x147B9A).
17. (05:43) The handoff zip (/home/claude/work/in/handoff/x/...): implement its DT2 UI elements not
    yet in the firmware (preset pool, project sample rename, slice/TRIM, bank tabs, SRC miniature...).
18. Final: gate CLEARED, a video of every component, one zip: build, source, changelog since v0.63.

## Done

- Packer: upstream 09f3bc8's aplibopt + section.compress (depack-checked). USB: 2,008,991 of
  2,097,152 (88,161 free). DSP: 1,022,516 of 1,048,575 unpacked (26 KB). emu_depack_check PASS.

## Notes
