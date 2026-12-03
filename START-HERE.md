# Start here: continuing DN2mod

DN2mod is an unofficial firmware mod for the Elektron Digitone II, on stock OS 1.11. This file is the way in for
whoever picks the work up next: the owner, or a Claude session. It points to the registries in `docs/registry/`,
which say what the mod does, what each build is, what is open, what was decided, and what the gate checks.
Every entry there has a label (`F-`, `B-`, `O-`, `D-`, `G-`) so notes, commits and conversations can name it:
"O-03 is fixed in v0.647", "F-13 changed".

## Latest stable release · v0.648

- **v0.648** promotes the exact image that passed the full M4 emulator gate as 0.648 T2 RC7. Its on-device build ID is `0.648-t2`. The validated image has SHA-256 `f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9`. Physical-unit checks are listed in [FIRMWARE.md](FIRMWARE.md#v0648).
- [Build v0.648 from source](docs/BUILD-0.648-t2-rc7.md) or use the [fork patcher](patcher/). Both use your own Elektron inputs.
- [Changes since 0.646](docs/CHANGELOG-0.648-t2-rc7.md) · [Build history](docs/registry/BUILDS.md) · [Open issues](docs/registry/OPEN.md).

## Read in this order

1. `CLAUDE.md`: the shipping rule (no build goes to the unit without CLEARED TO FLASH on that exact file) and
   the publishing steps.
2. `docs/registry/DECISIONS.md`: the owner's standing rules and decisions.
3. `docs/registry/OPEN.md`: what is open, and the next step for each.
4. `docs/registry/FEATURES.md`: what the mod does, and where each feature's code, checks and notes are.
5. The feature's own note (FEATURES.md names it) and this line's changelog,
   `docs/CHANGELOG-v0.63-to-v0.637.md` (it covers this line through v0.647).

## The registries

| file | labels | what it holds |
|---|---|---|
| `docs/registry/FEATURES.md` | F-01 .. | every feature, in the build or not: status, the version it came in, its checks, where to read |
| `docs/registry/BUILDS.md` | B-01 .. | this line's builds: version, sha256, the gate's verdict, where the file is |
| `docs/registry/OPEN.md` | O-01 .. | open problems and unfinished work, with what is known and the next step |
| `docs/registry/DECISIONS.md` | D-01 .. | rules and decisions: who decided, when, and why |
| `docs/registry/GATE.md` | G-01 .. | the gate's steps, what each checks and how long it takes on the M4; the quick run |
| `docs/registry/FILES.md` | | where everything is: this repository, the Mac, the release folders |
| `docs/registry/GLOSSARY.md` | | the words the notes use |

## Making the next version

1. **Branch** from the desired release commit on `mnm-fx-routing`. Read the feature's F- row and its note first.
2. **Change, then build.** Bump `VERSION`, run `python3 scripts/gen_waverider_code.py` (the version is compiled
   into the ColdFire code), and build with `dnfw mods apply` (the command is in `docs/registry/FILES.md`). Name
   the build `DN2mod-v0NNN-rcK.syx`.
3. **Check in the cloud:** the unit tests, the fast steps (G-01 to G-08) and the steps the change reaches
   (`ship_gate.py ... --only STEP,STEP`). Never the full gate in the cloud (D-03).
4. **Check on the M4.** Update the bench (`extras/tools/mkoverlay.py`, in the bench package), then
   `run_m4_quick.command` for a DSP change, then `run_m4.command` for the full gate. The results zip comes back.
5. **Release only on CLEARED TO FLASH** for that exact file (D-01): a release folder like
   `~/Desktop/sharq/DN2mod-v0646/` (the build, a README with what to test, the changelog entry), and its patcher
   bundle here: `python scripts/web_bundle.py BUILD.syx X.Y NAME patcher`, committed and pushed (D-38).
6. **Update the registries in the same commit as the change:** the F- row, a new B- row, O- items closed or
   opened, a D- entry for anything the owner decided.

## How the registries are kept

- A label is never reused or renumbered. A removed feature keeps its row, with its status and version.
- Statuses: **IN** (in the current build), **REMOVED vX**, **NOT IN THIS LINE**, **NOT STARTED**, **DROPPED**.
- A closed O- item moves to the Closed table with the version that closed it and how that was checked.
- A D- entry gives the owner's words or their gist, with the date. A later decision that replaces it says so, and
  the old one is marked SUPERSEDED, never deleted (`docs/PRINCIPLES.md`: accumulate knowledge).
- Facts about what was measured stay in the notes and the changelog; the registries point to them.
