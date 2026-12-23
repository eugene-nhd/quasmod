# DECISIONS: standing rules and the owner's decisions

Each entry says what holds, who decided and when, and where the evidence is. A later decision
that replaces one says so, and the old one is marked SUPERSEDED, never deleted. `CLAUDE.md` is the authority on
the shipping and publishing rules; this file indexes them with the rest.

## Safety and shipping

| label | what holds | who, when | where |
|---|---|---|---|
| D-01 | **No build goes to the unit until `scripts/ship_gate.py` prints CLEARED TO FLASH on that exact file.** Not a smaller change, not a rebuild of something that passed, not a docs-only rebuild. An unchecked gate is a failed gate. | owner, 2026-10-11: "we absolutely CANNOT risk anything that will potentially harm my unit" | `CLAUDE.md`, `docs/SAFETY.md` |
| D-02 | A build without CLEARED TO FLASH reaches the owner only when he asks for it in so many words. It is named `-pregate`, its README says so, and it is never called cleared. | owner, 2026-11-26 (v0.643) and 2026-11-27 23:03 (v0.645: "I want a build to be made from an output from THIS run, I would consider it Passing") | B-14, B-16 |
| D-03 | **Cloud runs are targeted checks only**: unit tests, the fast steps, single emulator steps. Full SHARC and ColdFire runs that test every part run on the owner's M4 bench. | owner, during v0.64x: "As long as they are not full SHARQ and cold fire test runs that evaluate every single component" | GATE.md |
| D-04 | Step by step first: a step whose inputs changed runs alone (`--only`) until it passes, then the full gate. No test or script edit once a full run has started. | owner, 2026-11-01 | `CLAUDE.md` |
| D-05 | Exact reuse: a step's earlier pass is reused only when nothing it read has changed (traced and hashed). Never widen what counts as unchanged. | owner, 2026-10-25 | `CLAUDE.md`, `scripts/gate_cache.py` |
| D-06 | Bump `VERSION` and regenerate the ColdFire code before the first build of a release, so the screen shows the right version. | owner, 2026-11-07 (v0.44 was gated twice showing 0.43) | `CLAUDE.md` |
| D-07 | "Be cautious when writing your code." | owner, v0.64x | |
| D-08 | The M4 bench uses all 10 cores; a failed step must not mean redoing the whole run; a step slower than the others is a reason to look at how it checks. | owner, v0.644: "utilize all 10 cores in parallel ... If a parameter fails, that should not entail a full run redo" | `docs/CHANGELOG-v0.63-to-v0.637.md` (v0.644); GATE.md |

## Privacy

| label | what holds | who, when | where |
|---|---|---|---|
| D-10 | The firmware, the stock images and their sections, and the Machinedrum, Monomachine and Digitakt II material are Elektron's: never shared. No firmware bytes in the repository; builds live only on the `builds` branch and the owner's Mac. | owner, standing | `docs/HANDOVER.md`, `.gitignore` |
| D-11 | The claude.ai project's notes hold no firmware addresses. | owner, v0.64x | |
| D-12 | The upstream's rule for De-Pattern's site and repository: signed De-Pattern, never with the upstream owner's name or email. This fork is published under its own account (D-38). | upstream (`CLAUDE.md`) | |
| D-13 | Not every file in the owner's shared folders is DN2mod's: leave the others alone. | owner, v0.64x | |

## Publishing

| label | what holds | who, when | where |
|---|---|---|---|
| D-20 | The upstream publishes each cleared build to its `FIRMWARE.md`, its `builds` branch, De-Pattern's patcher site and Discord (`CLAUDE.md`). This line publishes to the fork instead (D-38). | upstream (`CLAUDE.md`) | |
| D-38 | This line is public as the fork `marky1389/mnm-fx-and-routing-fork`, branch `mnm-fx-routing`: the source and, in `patcher/`, each cleared build's patcher bundle. Never a `.syx`, the stock files, or anything else of Elektron's. | owner, 2026-11-28 | `patcher/README.md` |
| D-21 | Test builds are versioned `X.Y-tN`, gated like releases, published under TEST and announced only when the owner asks. | owner, 2026-11-14 | `CLAUDE.md` |

## The instrument

| label | what holds | who, when | where |
|---|---|---|---|
| D-30 | Every machine picked in MACHINE SEL gets VOICES 1 (stock's too). | owner, 2026-11-24: "all instruments added should have unison set to 1" | F-03, v0.640 |
| D-31 | The FX machine picked from MACHINE SEL gets VOICES DYN; the sweep no longer checks it. | owner, 2026-11-27 (rc4): "i wouldnt consider that a fail. i think that has no effect" | F-09, v0.645 |
| D-32 | MACHINE SEL's order: Swarmer, spacer, FX, spacer, Machinedrum, SID, then the rest; the italic fx logo. | owner, v0.645 | F-01 |
| D-33 | The FLTR list: stock's six, a divider, then MnM Chorus, Flanger, Phaser, Ring Mod, Reverb, Flt+Dly. MnM Filter and MnM Delay stay types (older projects load and play them) but are not offered. | owner, v0.645: "keep filter plus delay and remove the other two" | F-12 |
| D-34 | FLEX out of the firmware, to make room in the 2 MiB image; an older project's FLEX track loads as ONESHOT. | owner, 2026-11-19: "Omit Flex from this existing firmware" | F-55, `docs/flex-removal.md` |
| D-35 | DPRO-BBOX dropped. | owner, 2026-11-23 19:49: "don't even worry about BBox" | F-71 |
| D-36 | A p-lock check and the heaviest set-up test for v0.645 were not needed. | owner, 2026-11-27 (rc4) | |
| D-37 | This line does not carry the published line's HOLD, PROJECT RAM banks, NXT slides or MIDI-track arpeggiator; only its packer came across (v0.636). MIDIARP is a separate mod. Whether to bring them in is open. | as built, 2026-11-19 on | F-60 to F-63, O-08 |

## D-39 · v0.647 validation scope (owner, 2026-11-29)

Base the round on v0.646. The owner authorized read-only upstream research and personal emulator evaluations, with the M4 reserved for the final check. Keep the original project and bank A intact. Negative DSND inverts the wet signal. DTIM takes fine lock values, then discards fractional precision according to the original Monomachine delay table. Deliver source and test evidence, with no flashable build, RC, publication or firmware patcher.

## D-40 · v0.648 sampler evaluation

The owner requested a local emulator walkthrough before a hardware test. Remove automatic DSP warnings, use the stock blinking transpose badge for sampler tracks, keep tempo snapping on FUNC and audible delay movement on ordinary turns. Put Preview and Auto Preview at the bottom of the selected sample’s action menu. Keep relative parameter locks active by default and restore the stock TRIG encoder slots. Evaluate banks B–H separately. The local-evaluation phase preceded the RC7 source release (D-42).


## D-41 · Bank A sample browsing

The owner restricted the visual revision and its grade to the sample browser opened from Digitakt sample instruments. Bank A is the only bank. Compare the drawer, font, highlight, menus and navigation against both supplied recordings. Keep the global recorder and machine selector outside this revision. Publication of the cleared RC7 source is recorded in D-42.

## D-42 · RC7 fork publication

On December 2, 2026 the owner requested publication of the validated RC7 source to this fork. The fork distributes the build code and instructions. Players supply their own stock inputs and build the SysEx locally.

## D-43 · v0.648 stable

The owner promoted the gate-cleared 0.648 T2 RC7 image to v0.648 stable. The stable release uses the same firmware source, patcher ZIP and SysEx hash recorded for RC7. The patcher shows v0.648 and the instrument displays the embedded build ID `0.648-t2`. [Release record](../../FIRMWARE.md#v0648)

## D-44 · 0.648-t27 SLICES trig mode (owner, 2026-12-13)

The owner asked for the Digitakt II's SLICES trig mode on top of T26 ("works exactly like a digitakt 2's slice trig
mode would work"), in an independent folder, with an updated final gate to run and an UNVALIDATED SysEx of the build.
The SysEx is marked UNVALIDATED / PRE-GATE — DO NOT FLASH until the full gate clears that exact file (D-01, D-02).
DSP section 7 stays T26's byte for byte. Saving the mode as SLICES is left open (O-17).

## D-45 · 0.648-t28, 2026-12-13

The owner requested a fix for the same-track SLICES conflict. Carry each key's slice with its
own OS 1.11 note and recorder messages. Preserve voice allocation and the DSP. See
[the event path](../t28-slice-ownership.md). Only a fresh full run may clear this build.

## D-46 · 0.648-t29, 2026-12-14

The owner requested a slice editor playhead, quicker +Drive preview and editing,
and faster fresh gates. Preserve T28's sound, event ownership and Bank A. Use
the established DN2 TDM link with both checksums. No speculative wiring or clock
changes. The gate runs in parallel only for isolated jobs within its worker and
memory limits. Keep release and hardware evidence separate. See
[the T29 changes](../CHANGELOG-0.648-t29.md).

## D-47 · va4 t58/t59, 2026-12-22

Eugene accepted a 0.67 ms note-start delay on VA4 tracks as the fix for the note-start pops: a note starts one DSP
block after its trig, the trig block fading the old sound to 0, so the DN2's own trigger fade or mute of that block
takes nothing audible. A note after a sounding voice rises over 4 blocks. Document it and look further into the DN2's
mute later (O-25).
