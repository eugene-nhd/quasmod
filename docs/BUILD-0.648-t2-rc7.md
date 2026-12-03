# Build DN2mod v0.648

Stable v0.648 for Digitone II OS 1.11 uses the image cleared as 0.648 T2 RC7. Its `VERSION` file and its screen readout identify the build as `0.648-t2`. The [fork patcher](../patcher/) uses the player's four Elektron firmware inputs. For a command-line build, use Python 3.11 or newer and a C compiler. The validated SysEx is 2,600,352 bytes and has SHA-256 `f00ae5e8585a05d0586bc3353abdf55532ff796f7848cfdbe750f0ab49a358f9`.

## Command line

Run these commands from the root of the checkout. Set the four paths to your local stock files. The Digitakt input is the extracted OS 1.17 section 7, and Machinedrum uses the OS 1.63 binary. The offline bench already provides both.

```bash
export DT2_SECTION7="/path/to/dt2s117/section_7_BLOB.bin"
export MD_OS_BIN="/path/to/md163/md_uw_os1.63.bin"
export MNM_OS="/path/to/mnm132/mnm_os1.32b.syx"
dn2_stock="/path/to/Digitone_II_OS1.11.syx"
release_dir="$(mktemp -d)"

PYTHONPATH=src python3 -c 'from dnfw.cli.main import main; raise SystemExit(main())' \
    mods apply "$dn2_stock" --mod waverider -o "$release_dir/DN2mod_v0.648_MNM-FX-ROUTING_OS1.11.syx"
shasum -a 256 "$release_dir/DN2mod_v0.648_MNM-FX-ROUTING_OS1.11.syx"
```

The build uses the checked-in ColdFire patches and SHARC objects. For changes to their generators, follow the regeneration steps in `bench/rc7/validator/runner/inside.sh` with the offline bench toolchain.

## Reproduce the M4 validation

The December 2 run used an existing offline DN2bench installation, OrbStack and the bench Python environments with NumPy. Its source is under `bench/rc7/`. After building v0.648 above, run the following in the same shell. Set `DN2_BENCH_DIR` to the installed bench first if needed.

```bash
repo="$(pwd -P)"
ln -s "$repo" "$release_dir/source"
ln -s "$repo/bench/rc7/runner" "$release_dir/runner"
cp "$release_dir/DN2mod_v0.648_MNM-FX-ROUTING_OS1.11.syx" "$release_dir/DN2mod-v0648t2-rc7-UNVALIDATED.syx"
bash bench/rc7/validator/host.sh "$release_dir" "$repo/bench/rc7/validator" --check
bash bench/rc7/validator/host.sh "$release_dir" "$repo/bench/rc7/validator" --foreground
```

The validator rebuilds RC7 in its container, checks its exact hash, runs the emulator suites and writes its clearance receipt under `$release_dir/results/`. The RC7 runner uses the same hash and test roster as the full run. See [the release record](../FIRMWARE.md#v0648) for hardware checks.
