# GLOSSARY: the words the notes use

**The instruments.** **DN2**: the Digitone II. **DT2**: the Digitakt II. **MD**: the Machinedrum. **MnM**: the
Monomachine. **OS 1.11**: the stock Digitone II firmware the mod patches.

**The two processors.** **ColdFire**: the main processor (screens, keys, sequencer); the mod's C code
(`csrc/`) runs there. **SHARC**: the DSP that makes the sound; the mod's DSP programs (`src/dnfw/...`) are built into
the OS's section 7. **The link**: the connection between them that carries samples and settings (the sample link).

**The DSP's time.** **Block**: 0.67 ms of audio, the DSP's unit of work. **Frame**: one block's work; **P** is its
length in cycles (about 666,666). **Voice**, **slot**: one of the DSP's 16 voices; the DN2 gives each note a slot.
**The guard** (`dnfw.perc.guard`): decides each block whether each of our voices fits in what is left of the
frame. **LIMIT**: how far into the frame our voices may run. **TAIL**: stock's work after our voices.
**FLOOR** (60,000 cycles): what a Machinedrum or Monomachine voice is assumed to need; **FLOOR_SMP** (30,000):
a sample voice's. **Settled** (0.648-t17 round 2): a Monomachine voice that has played its last three blocks with no
note and nothing it reads changed; the guard then expects it to cost 1.5 x the larger of its last two blocks instead
of its machine's floor, never more than that floor would. **RESERVE**: time held back for sample voices. **Left out**: a voice skipped for a block (DSP
OVERLOAD counts these); **struck**, **stolen**: a sample voice stopped for the rest of its note, a synth voice given
up after two misses. **Overrun**: the DSP running past its frame, the thing the guard exists to prevent.

**Machine types** (the TYPE numbers the code uses): 0 to 4 stock's (0 FM Tone, 1 WaveTone, 2 FM Drum, 3 Swarmer, 4 MIDI);
5 Machinedrum (inside: PERC); 6 SID 6581; 7 DPRO Wave; 8 Oneshot; 9 Werp; 10 Stretch; 11 Repitch; 12 Grid;
13 Slice; 14 DPRO Ddrw; 15 DPRO Dens; 16 VO-6; 17 retired (FLEX; loads as Oneshot); 18 FM+ Stat; 19 FM+ Par;
20 FM+ Dyn; 21 the FX machine; 22 GND Sin; 23 GND Nois; 24 SWAVE Saw; 25 SWAVE Puls; 26 SWAVE Ens (0.648-t17).

**FLTR types** (the filter slot): stock's 0 to 5; the mod's 6 MnM Chorus, 7 Flanger, 8 Phaser, 9 Ring Mod,
10 Reverb, 11 MnM Filter, 12 MnM Delay, 13 MnM Flt+Dly.

**Routing.** **Route**: one track's sound sent into another's chain. **Hop**: one route in a series. **Chain**:
a track's filter, BASE/WDTH, AMP, overdrive, pan, level, effect and sends. **Carrier**: the voice a track's
effect runs on once its voices are summed.

**Samples.** **Pool**, **PROJECT RAM**: a project's own samples, the slots its tracks play. **Library**,
**+DRIVE**: the samples kept on the +Drive, in folders. **Slot**: a pool entry (A001 ...).

**Testing.** **The gate**: `scripts/ship_gate.py`, 69 steps (GATE.md). **CLEARED TO FLASH**: its verdict when every
step passes on that exact file, recorded in `BUILD.syx.gate.json`. **rc**: a release candidate (`-rc3`).
**Pre-gate**: a build the owner asked for before the gate cleared it (D-02). **Quick run**: the 17 steps a DSP change
reaches; a check, never a pass. **Reuse cache**: a step's earlier pass, reused only while nothing it read changed.
**The M4 bench**: the gate in a Docker image on the owner's M4 Mac (`DN2bench`); **overlay**: the files changed
since the bench's parts; **MANIFEST**: every file's sha256, checked before each run. **digikit**: the ColdFire
emulator kit. **The SHARC runner**: the SHARC emulator the DSP steps use. **selache**: the SHARC assembler.

**The lines.** **This line**: v0.631 to v0.646, after v0.63. **The published line**: v0.64 HOLD to v0.67 MIDIARP,
published on De-Pattern's patcher (O-08).
