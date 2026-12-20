# quasmod

**A firmware mod for the Elektron Digitone II (OS 1.11)**. It adds the Digitakt II's sample
machines, with a better slice editor, fast +Drive loading and stereo samples, and makes room for new synth
machines.

**Status: test builds only (1.0-tN), not released.** There is no patcher or download yet. Don't flash a build
you made yourself unless you have proved recovery works on your unit
(`docs/SAFETY.md`).

No Elektron firmware is in this repository. A build is made from your own copy of Elektron's OS files.

## Credits

quasmod is the fourth in a line of forks, each AGPL-3.0:

1. **[dn2_firmware_explore](https://github.com/xrcstrecords/dn2_firmware_explore)** by Ángel Linares: the
   firmware map, the build tooling and the first new machine. Its README: [`docs/UPSTREAM-README.md`](docs/UPSTREAM-README.md).
2. **[DN2mod](https://github.com/De-Pattern/dn2mk2-firmware)** by De-Pattern: the Digitakt sample machines,
   the +Drive sample pools, the recorder, the slice editor, the test gate and most of the machines, to v0.648.
3. **[DN2MK2-MNMFX](https://github.com/marky1389/mnm-fx-and-routing-fork)** by kittito: the Monomachine and
   Machinedrum work (removed here), his rework of the sample machines, and the SLICES trig mode (t27), built
   from our write-up of it. His README, with De-Pattern's: [`docs/README-kittito-t29.md`](docs/README-kittito-t29.md).
4. **quasmod** by Eugene Park, with Claude: everything in [`docs/CHANGES-QUASMOD.md`](docs/CHANGES-QUASMOD.md).

Also: the projects in [`THIRD-PARTY.md`](THIRD-PARTY.md), and digikit (GPL-2.0-or-later) and selache
(GPL-3.0), used as external tools.

Not affiliated with Elektron. *Digitone*, *Digitakt*, *Machinedrum* and *Monomachine* are Elektron's; names
are used only to say what a machine is modelled on.
