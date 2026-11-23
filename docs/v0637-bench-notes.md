# How the v0.637 bench was rebuilt (2026-11-23, cloud workspace, Ubuntu 24.04, 2 cores)

From the v0.636 handover zip and dn2mk2-bench-main, under `/home/claude/dn2`:

1. apt: `gcc-m68k-linux-gnu=4:13.2.1-2ubuntu1 binutils-m68k-linux-gnu=2.42-4ubuntu2.10` (+ gcc-13-m68k,
   cpp-13-m68k), cmake 3.28.3, python3.12-venv; Python 3.13 with pytest 9.1.1, pytest-xdist, numpy, pillow.
2. `repo/` = `git clone dn2mod.git`, branch v0636 (9ba7eba), then branch v0637.
3. The handover's dependencies copied beside it: digikit, digikit-wt-sharcemu, digitone-2-modding-skill,
   dsp56300, elektron-firmware-tool, mnm-research, mnm132, monomodule, sec111, selache, selache-binaries.
4. digikit: `uv sync --frozen --python /usr/bin/python3.12`, then the bench's archived
   `emulator/libunicorn.so.2` over the venv's (unicorn_compat: compatible; EMAC probe: halves fractional).
5. Snapshots: the bench's `snapshots/dn2-1.11/*` and `candidates/ui800M-v014.snap` into
   `digikit/out/snapshots/dn2-1.11/`; `snapshots/sharc/m2_init_75fdd2cdcbab.*` into `repo/out/waverider/`.
6. selache: `cargo build --release` (CARGO_TARGET_DIR=/root/selache-target; its selas is byte-identical to
   the handover's `selache-binaries/selas`); selmap: `repo/tools/selmap`, CARGO_TARGET_DIR=/root/selmap-target.
   **v0.637: the scripts now find selmap/selas under $HOME, /root, the repo, the bench, PATH, or `$SELMAP`
   / `$SELAS`** (the owner's gate9 decode failure was selmap hard-coded under /root).
7. Stock files: the owner's Digitone II 1.11 (2af43e65...), Digitakt II 1.17, MnM 1.32B, MD UW 1.63 .syx;
   `md163/md_uw_os1.63.bin` the owner's flash image (68542e30..., the manifest's); goldens (md, mnm-out,
   fascia), the DT2 reader, `dt2s117/section_7_BLOB.bin` (dnfw extract), `/mnt/d/...` compatibility
   links, `tools/make_00_resources.py` for `repo/00_Resources`.
8. **No PyPy**: this workspace's proxy refuses downloads.python.org, so the gate's SHARC parts ran under
   CPython (the same checks, about 3x slower). The owner's bench has PyPy.

Check: `dnfw mods apply` on 9ba7eba gives b01940682a366f440e605e7e6a490408a50de7516a2231dafddeeeb873143c77,
byte for byte the build the owner gated (SOURCE-STATE.txt).

Runs: `run_only.sh BUILD STEPS LOG` = `ship_gate.py ../Digitone_II_OS1.11.syx BUILD --venv
../digikit/.venv/bin/python --digikit-sharc ../digikit-wt-sharcemu --only STEPS` with
`DT2_SECTIONS=../sec111 PYTHONPATH=$HOME/dn2/digikit:$HOME/dn2/digikit/tools`.
