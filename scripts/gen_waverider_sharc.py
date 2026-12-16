"""Package Waverider's SHARC objects for `dnfw.waverider.dsp` (Milestone 5).

    python scripts/gen_waverider_sharc.py [--assemble]

`dnfw.waverider.dsp` applies committed objects, never an assembler, so the mod runs
anywhere. This writes `src/dnfw/waverider/sharc_code.json` from:

- every object under `csrc/waverider/sharc/` the build ships (PERC, the filters, the
  machines, the stubs) -- each (re)written from its `.asm` with selas when `--assemble`;
- the entry `JUMP 0x180200;`, one selas-assembled instruction (`--assemble`), or
  the previous `sharc_code.json`'s copy.

Each object carries its source's sha256 (LF-normalised), and without `--assemble` a
source that no longer matches its committed object is refused, as the Milestone 3/4
gates do. selache (GPL-3.0) is a tool here; nothing of it is copied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from dnfw.waverider import dsp  # noqa: E402

SHARC = ROOT / "csrc" / "waverider" / "sharc"
TOOLCHAIN = "selache selas -proc ADSP-21569 (js216/selache 2b26d3b, GPL-3.0, WSL)"
ENTRY_LINE = f"JUMP {dsp.COUNT_SW:#x};"           # the block counter, which goes on to PERC
IDLE_LINE = f"JUMP {dsp.IDLE_SW:#x};"
EMARK_LINE = f"JUMP {dsp.EMARK_SW:#x};"
LOOKUP_LINE = f"I5 = {dsp.LOOKUP16_DM:#x};"
FMAP_LINE = f"I5 = {dsp.FMAP16_DM:#x};"            # v0.632: the filter map's base (the effects read 0)
PVMIX_LINE = f"JUMP {dsp.PVMIX_SW:#x};"           # v0.25: the driver's call of 0x1c9d3f, via the preview        # the machine lookup's base (v0.13)


def sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def committed(name: str) -> dict:
    src, obj = SHARC / f"{name}.asm", SHARC / f"{name}.json"
    spec = json.loads(obj.read_text(encoding="utf-8"))
    if spec["source_sha256"] != sha(src):
        raise SystemExit(f"{obj.name} is stale for {src.name}: rerun with --assemble")
    return spec


def assemble(name: str, load_sw: int, work: pathlib.Path) -> dict:
    import sharc_waverider_m3 as m3  # noqa: PLC0415  (needs WSL only when assembling)
    src = SHARC / f"{name}.asm"
    be, offsets = m3._selas(src, work)
    spec = {"source": src.relative_to(ROOT).as_posix(), "source_sha256": sha(src),
            "toolchain": TOOLCHAIN, "section": "seg_pmco", "load_sw": hex(load_sw),
            "object_parcels_be": be.hex(), "instruction_offsets": offsets}
    (SHARC / f"{name}.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8",
                                        newline="\n")
    return spec


def one_jump(line: str, at_sw: int, work: pathlib.Path) -> dict:
    import sharc_waverider_m3 as m3  # noqa: PLC0415
    be, _ = m3._selas_line(line, work)
    return {"source": line, "toolchain": TOOLCHAIN, "at_sw": hex(at_sw), "object_parcels_be": be.hex()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--assemble", action="store_true")
    ap.add_argument("--mfx2", action="store_true", help="assemble mfx2.asm only (v0.636)")
    ap.add_argument("--ping", action="store_true", help="assemble ping.asm only (v0.636)")
    a = ap.parse_args(argv)
    old = json.loads(dsp.CODE.read_text(encoding="utf-8")) if dsp.CODE.exists() else {}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        if a.assemble:
            perc = assemble("perc", dsp.PERC_SW, work)
            smp = assemble("smp", dsp.SMP_SW, work)
            idle = assemble("idle_load", dsp.IDLE_SW, work)
            count = assemble("block_count", dsp.COUNT_SW, work)
            emark = assemble("entry_mark", dsp.EMARK_SW, work)
            ping = assemble("ping", dsp.PING_SW, work)
            pvmix = assemble("pvmix", dsp.PVMIX_SW, work)
            from dnfw.sampler import stereo as ST  # noqa: PLC0415
            stereo = assemble("stereo", ST.CODE_SW, work)
            import sharc_resolve_jumps as RJ  # noqa: PLC0415
            from dnfw.sampler import stereo as ST  # noqa: PLC0415
            lab = RJ.labels((SHARC / "stereo.asm").read_text(encoding="utf-8"))
            sjumps = [one_jump(f"CJUMP {ST.CODE_SW + stereo['instruction_offsets'][lab[f'wr_st_t{k}']] // 2:#x} (DB);",
                               site, work) for site, k in ST.SITES]
            sjumps += [one_jump(f"JUMP {ST.CODE_SW + stereo['instruction_offsets'][lab[name]] // 2:#x};", site, work)
                       for name, site in (("wr_st_smid", ST.MID_SITE), ("wr_st_spre", ST.SUM_PRE_SITE),
                                          ("wr_st_spost", ST.SUM_POST_SITE), ("wr_st_span", ST.PAN_SITE))]
            pjump = one_jump(PVMIX_LINE, dsp.PVMIX_SITE_SW, work)
            ejump = one_jump(EMARK_LINE, dsp.CALL_SITE_SW, work)
            ojump = one_jump(f"JUMP {dsp.OUTPUT_MARK_SW:#x};", dsp.OUTPUT_SITE_SW, work)
            lptr = one_jump(LOOKUP_LINE, dsp.LOOKUP_SITE_SW, work)
            fptr = one_jump(FMAP_LINE, dsp.FMAP_SITE_SW, work)
            jump = one_jump(ENTRY_LINE, dsp.ENTRY_SW, work)
            ijump = one_jump(IDLE_LINE, dsp.IDLE_SITE_SW, work)
            mfx2 = assemble("mfx2", dsp.MFX2_SW, work)
            m2jump = one_jump(f"JUMP {dsp.MFX2_SW:#x};", dsp.MFX2_SITE_SW, work)
            m2stock = one_jump(dsp.MFX2_SITE_STOCK_LINE, dsp.MFX2_SITE_SW, work)
            mfx2z = assemble("mfx2z", dsp.MFX2Z_SW, work)
            mzjump = one_jump(f"JUMP {dsp.MFX2Z_SW:#x};", dsp.MFX2Z_SITE_SW, work)
            mzstock = one_jump(dsp.MFX2Z_SITE_STOCK_LINE, dsp.MFX2Z_SITE_SW, work)
            mfx2e = assemble("mfx2e", dsp.MFX2E_SW, work)              # 0.648-t18
            lp0 = assemble("lp0", dsp.LP0_SW, work)                    # the fast link's receiver
        else:
            perc = committed("perc")
            smp = committed("smp")
            idle = committed("idle_load")
            count = committed("block_count")
            emark = committed("entry_mark")
            ping = assemble("ping", dsp.PING_SW, work) if a.ping else committed("ping")
            pvmix = committed("pvmix")
            stereo = committed("stereo")
            sjumps = old["stereo_jumps"]
            pjump = old["pvmix_jump"]
            ejump = old["emark_jump"]
            ojump = old["output_jump"]
            lptr = old["lookup_ptr"]
            if "fmap_ptr" not in old:
                raise SystemExit("no filter map pointer committed yet: run with --assemble")
            fptr = old["fmap_ptr"]
            if "entry_jump" not in old or "idle_jump" not in old:
                raise SystemExit("no entry or idle JUMP committed yet: run with --assemble")
            jump, ijump = old["entry_jump"], old["idle_jump"]
            # v0.636: the post-sum effects (assembled on their own: scripts/gen_mfx2_asm.py, then
            # `--mfx2`, or everything with --assemble)
            if a.mfx2 or not (SHARC / "mfx2.json").exists():
                mfx2 = assemble("mfx2", dsp.MFX2_SW, work)
            else:
                mfx2 = committed("mfx2")
            # v0.638: the site moved (sw 0x1C2557 -> 0x1C304F): the committed pair is kept only for this site
            here = hex(dsp.MFX2_SITE_SW)
            m2jump = old.get("mfx2_jump") if (old.get("mfx2_jump") or {}).get("at_sw") == here else None
            m2jump = m2jump or one_jump(f"JUMP {dsp.MFX2_SW:#x};", dsp.MFX2_SITE_SW, work)
            m2stock = old.get("mfx2_site_stock") if ((old.get("mfx2_site_stock") or {}).get("at_sw") == here and
                                                     old["mfx2_site_stock"].get("source") == dsp.MFX2_SITE_STOCK_LINE) else None
            m2stock = m2stock or one_jump(dsp.MFX2_SITE_STOCK_LINE, dsp.MFX2_SITE_SW, work)
            # v0.642: the routed sources' zeroing after stock's sends (scripts/gen_mfx2_asm.py writes it too)
            if a.mfx2 or not (SHARC / "mfx2z.json").exists():
                mfx2z = assemble("mfx2z", dsp.MFX2Z_SW, work)
            else:
                mfx2z = committed("mfx2z")
            zhere = hex(dsp.MFX2Z_SITE_SW)
            zline = f"JUMP {dsp.MFX2Z_SW:#x};"
            mzjump = old.get("mfx2z_jump") if ((old.get("mfx2z_jump") or {}).get("at_sw") == zhere and
                                               old["mfx2z_jump"].get("source") == zline) else None
            mzjump = mzjump or one_jump(zline, dsp.MFX2Z_SITE_SW, work)
            mzstock = old.get("mfx2z_site_stock") if ((old.get("mfx2z_site_stock") or {}).get("at_sw") == zhere and
                                                      old["mfx2z_site_stock"].get("source") == dsp.MFX2Z_SITE_STOCK_LINE) else None
            mzstock = mzstock or one_jump(dsp.MFX2Z_SITE_STOCK_LINE, dsp.MFX2Z_SITE_SW, work)
            # 0.648-t18: MNM DLY's EQ and SRR (scripts/gen_mfx2_asm.py writes it too)
            if a.mfx2 or not (SHARC / "mfx2e.json").exists():
                mfx2e = assemble("mfx2e", dsp.MFX2E_SW, work)
            else:
                mfx2e = committed("mfx2e")
            lp0 = committed("lp0")
    if dsp.EMARK_SW + emark["instruction_offsets"][6] // 2 != dsp.OUTPUT_MARK_SW:
        raise SystemExit("BUG-04: stock output mark JUMP would miss the second routine in entry_mark.asm")
    spec = {"note": "generated by scripts/gen_waverider_sharc.py; do not edit",
            "perc": {k: v for k, v in perc.items() if k != "instruction_offsets"},
            "smp": {k: v for k, v in smp.items() if k != "instruction_offsets"},
            "entry_jump": jump,
            "idle_load": {k: v for k, v in idle.items() if k != "instruction_offsets"},
            "idle_jump": ijump,
            "block_count": {k: v for k, v in count.items() if k != "instruction_offsets"},
            "entry_mark": {k: v for k, v in emark.items() if k != "instruction_offsets"},
            "emark_jump": ejump,
            "output_jump": ojump,
            "lookup_ptr": lptr,
            "fmap_ptr": fptr,
            "ping": {k: v for k, v in ping.items() if k != "instruction_offsets"},
            "pvmix": {k: v for k, v in pvmix.items() if k != "instruction_offsets"},
            "pvmix_jump": pjump,
            "stereo": {k: v for k, v in stereo.items() if k != "instruction_offsets"},
            "stereo_jumps": sjumps,
            "mfx2": {k: v for k, v in mfx2.items() if k != "instruction_offsets"},
            "mfx2_jump": m2jump,
            "mfx2_site_stock": m2stock,
            "mfx2z": {k: v for k, v in mfx2z.items() if k != "instruction_offsets"},
            "mfx2z_jump": mzjump,
            "mfx2z_site_stock": mzstock,
            "mfx2e": {k: v for k, v in mfx2e.items() if k != "instruction_offsets"},
            "lp0": {k: v for k, v in lp0.items() if k != "instruction_offsets"}}
    dsp.CODE.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {dsp.CODE.relative_to(ROOT)}: perc {len(perc['object_parcels_be']) // 2} B, ping {len(ping['object_parcels_be']) // 2} B, entry {len(jump['object_parcels_be']) // 2} B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
