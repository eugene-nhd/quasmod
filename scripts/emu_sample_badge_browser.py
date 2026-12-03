#!/usr/bin/env python3
"""Exercise the Digitakt track badge and sample context menu on the DN2 ColdFire panel."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from dnfw.sampler.machines import TYPE_OF
from emu_drive_nest import steps as library_fixture
from emu_v0647_locks import prepare


def badge_run(args, layout, sample):
    """Collect both physical OLED phases, ignoring duplicate completed frames."""
    folder = args.out / ("transpose-sample" if sample else "transpose-stock")
    machine, panel = prepare(SimpleNamespace(stock=args.stock, main=args.main,
                                              snapshot=args.snapshot, png_dir=folder))
    faults = len(machine.m.faults)
    kit = machine.long(0x800052a0)
    kind = TYPE_OF["ONESHOT"] if sample else 1
    for track in range(16):
        machine.write(kit + 52 + 1163 * track + 0xde, bytes([kind]))
    machine.write(layout["smp_overlay_dirty"], bytes.fromhex("00000001"))
    machine.flush()
    panel.settle(40_000_000)
    phases = {}
    trace = []

    def take(label):
        main = machine.long(0x44647980)
        assert panel.capture.last is not None
        lit = panel.panel.lit(panel.capture.last)
        def crop(left, top, right, bottom):
            return bytes(int((x, y) in lit) for y in range(top, bottom) for x in range(left, right))
        pixels = crop(1, 14, 14, 21)
        path = Path(panel.screen(label))
        trace.append(dict(name=label, png=path.name, panel_frames=panel.frames(),
                          badge=hashlib.sha256(pixels).hexdigest(),
                          top_right=hashlib.sha256(crop(106, 1, 127, 9)).hexdigest(),
                          pending=int.from_bytes(machine.read(main+536, 4), "big", signed=True),
                          active=int(machine.read(main+545, 1)[0])))
        return pixels

    phases["rest"] = take("rest")
    trk, trig1, plus, minus = (1,7), (3,0), (6,5), (6,7)
    panel.hold(trk,2_000_000)
    panel.hold(trig1,5_000_000)
    for label, value, key in (("plus1",1,plus), ("plus2",2,plus), ("plus1-return",1,minus),
                              ("zero",0,minus), ("minus1",-1,minus)):
        panel.tap(key, after=3_000_000)
        # The blank phase is the filled TRK badge. Capture the actual glyph
        # phase too, independent of which phase the emulator reached first.
        expected = {"blank", "value"}
        for _ in range(24):
            panel.settle(3_000_000)
            lit = panel.panel.lit(panel.capture.last)
            state = "blank" if all((x,y) in lit for x in range(1,14) for y in range(14,21)) else "value"
            if state in expected:
                phases[f"{label}-{state}"] = take(f"{label}-{state}")
                assert (trace[-1]["pending"],trace[-1]["active"]) == (value,1), trace[-1]
                expected.remove(state)
                if not expected:
                    break
        assert not expected, f"{label} missing OLED phase: {expected}"
    panel.let_go(trig1,3_000_000)
    panel.let_go(trk,10_000_000)
    phases["released"] = take("released")
    assert len(machine.m.faults) == faults, machine.m.faults[faults:]
    assert phases["plus1-value"] != phases["plus2-value"] != phases["minus1-value"]
    (folder/"trace.json").write_text(json.dumps(trace,indent=2)+"\n")
    return phases,trace


def browser_run(args, layout):
    """Use a preloaded +Drive directory, all menu interaction uses key events."""
    d = args.out/"browser"
    d.mkdir(parents=True,exist_ok=True)
    setup=library_fixture(layout)
    seq=setup[:setup.index("png:top")+1] + ["yes","wait:5","png:sample-file"]  # INCOMING/INC ONE
    def mem(name):
        return f"mem:{layout[name]:#x}:4"
    expected = []

    def check(label, store, menu, cursor, auto_preview):
        expected.append((label, store, menu, cursor, auto_preview))
        return [mem("smp_fb_store"), mem("smp_fb_menu"), mem("smp_fb_mcur"),
                mem("smp_fb_auto_preview"), f"png:{label}"]

    right = ["right", "wait:5"]
    left = ["left", "wait:5"]
    yes = ["yes", "wait:5"]
    down = ["down", "wait:3"]
    page_down = ["press:17", "wait:2", "down", "wait:2", "release:17", "wait:3"]
    # Saturate at the final action on both the six- and seven-row layouts,
    # then use one UP to check that PREVIEW is immediately above it.
    last_drive = page_down + down
    preview_drive = last_drive + ["up", "wait:3"]
    seq += right + check("actions", 1, 1, 0, 0)
    seq += preview_drive + check("preview-selected", 1, 1, 6, 0)
    seq += yes + [mem("smp_pv_state")] + check("preview-playing", 1, 0, 6, 0)
    seq += right + last_drive + check("auto-off", 1, 1, 7, 0)
    seq += yes + check("auto-on", 1, 1, 7, 1)
    seq += left + right + last_drive + check("auto-reopen", 1, 1, 7, 1)
    seq += yes + check("auto-off-again", 1, 1, 7, 0)
    seq += left + check("file-again", 1, 0, 7, 0)
    # Return from INCOMING to the drive and then the two stores. The
    # fixture's PROJECT RAM/INCOMING holds the KICK sample.
    seq += ["no", "wait:4"] * 2 + down
    if "smp_fb_bank_view" in layout:
        seq += yes + down                       # A000 OFF followed by A001 KICK
    else:
        seq += yes + yes                        # legacy RAM/INCOMING
    seq += ["png:ram-file"] + right + page_down + check("ram-auto-off", 0, 1, 6, 0)
    seq += yes + check("ram-auto-on", 0, 1, 6, 1)
    seq += left + right + page_down + check("ram-auto-reopen", 0, 1, 6, 1)
    seq += yes + ["up", "wait:3"] + check("ram-preview", 0, 1, 5, 0)
    seq += [mem("smp_cmds")] + yes + [mem("smp_cmds")] + check("ram-playing", 0, 0, 5, 0)
    seq += right + check("ram-actions-again", 0, 1, 0, 0)
    report=d/"guest.json"
    cmd=[sys.executable,"-u",str(ROOT/"scripts/emu_waverider_menu.py"),"--root",str(ROOT),
         "--build",str(args.build),"--snapshot",str(args.snapshot),"--steps",",".join(seq),
         "--png-dir",str(d),"--json",str(report)]
    with (d/"emulator.log").open("w") as log:
        subprocess.run(cmd,check=True,stdout=log,stderr=subprocess.STDOUT)
    result=json.loads(report.read_text())
    def values(name):
        return [int(v,16) for k,v in result["memory"].items() if k.split("@")[0]==hex(layout[name])]
    fields = ("smp_fb_store", "smp_fb_menu", "smp_fb_mcur", "smp_fb_auto_preview")
    observed = zip(*(values(field)[-len(expected):] for field in fields), strict=True)
    for (label, *wanted), actual in zip(expected, observed, strict=True):
        assert tuple(wanted) == actual, (label, wanted, actual)
    assert values("smp_pv_state")[-1] != 0, "Preview action did not issue +Drive playback"
    before, after = values("smp_cmds")[-2:]
    assert after == before + 1, ("pool Preview did not queue one DSP command", before, after)
    from PIL import Image, ImageChops

    def panel_image(name):
        with Image.open(d/(name + ".png")) as image:
            return image.convert("L").resize((128, 64), Image.Resampling.NEAREST)

    def drawer(name):
        return panel_image(name).crop((61, 9, 126, 64))

    # Columns 0..16 expose the parent list through the stock checkerboard
    # dimmer. A blank or stale parent during navigation used to look like a
    # valid drawer when only its labels and checkbox were compared.
    for parent, actions in (
        ("sample-file", ("actions", "preview-selected", "auto-off", "auto-on", "auto-reopen", "auto-off-again")),
        ("ram-file", ("ram-auto-off", "ram-auto-on", "ram-auto-reopen", "ram-preview", "ram-actions-again")),
    ):
        background = panel_image(parent)
        parent_pixels = {(x, y) for x in range(17) for y in range(64)
                         if y % 2 == 1 and (x ^ (y >> 1)) & 1 and background.getpixel((x, y))}
        assert parent_pixels, (parent, "missing parent-list pixels")
        for action in actions:
            screen = panel_image(action)
            actual = {(x, y) for x in range(17) for y in range(64) if screen.getpixel((x, y))}
            assert actual == parent_pixels, (action, "incorrect list under drawer", len(actual ^ parent_pixels))

    toggle_pixels = {}
    for store, off_name, on_name, reopened_name in (
        ("drive", "auto-off", "auto-on", "auto-reopen"),
        ("ram", "ram-auto-off", "ram-auto-on", "ram-auto-reopen"),
    ):
        off, on, reopened = map(drawer, (off_name, on_name, reopened_name))
        changed = ImageChops.difference(off,on).getbbox()
        assert changed and changed[0] >= 50 and changed[3] - changed[1] <= 5, (store, changed)
        assert ImageChops.difference(on,reopened).getbbox() is None, reopened_name
        toggle_pixels[store] = changed
    assert ImageChops.difference(drawer("auto-off"), drawer("auto-off-again")).getbbox() is None
    return dict(checkpoints=expected, toggle_pixels=toggle_pixels, pool_command_delta=after - before)



def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build",type=Path,required=True)
    parser.add_argument("--snapshot",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--layout",type=Path)
    parser.add_argument("--only",choices=["both","badge","browser"],default="both")
    args=parser.parse_args()
    args.build=args.build.resolve()
    args.snapshot=args.snapshot.resolve()
    args.out=args.out.resolve()
    args.main=args.build/"section_3_MAIN_OS.bin"
    args.stock=Path(os.environ["DT2_SECTIONS"])/"section_3_MAIN_OS.bin"
    args.out.mkdir(parents=True,exist_ok=True)
    os.environ.setdefault("DNFW_EMU_FLAGS", '{"weakptr":false}')
    os.environ["DT2_MAIN_IMG"]=str(args.stock)
    default=args.build/"waverider_layout.json"
    if not default.is_file():
        default=ROOT/"src/dnfw/mods/waverider_code.json"
    layout=json.loads((args.layout or default).read_text())["layout"]
    result={"main_sha256":hashlib.sha256(args.main.read_bytes()).hexdigest(),"cases":{}}
    if args.only in ("both","badge"):
        reference,stock_trace=badge_run(args,layout,False)
        test,test_trace=badge_run(args,layout,True)
        assert reference["rest"] != test["rest"], "sample badge did not replace SYN at rest"
        for tag in reference.keys()-{"rest"}:
            assert reference[tag]==test[tag], f"sample vs stock track badge differs at {tag}"
        stock_titles = {row["name"]: row["top_right"] for row in stock_trace}
        for row in test_trace:
            assert row["top_right"] == stock_titles[row["name"]], f"top-right status differs at {row['name']}"
        result["cases"]["badge"]=list(test)
    if args.only in ("both","browser"):
        result["cases"]["browser"]=browser_run(args,layout)
    report_name = "summary.json" if args.only == "both" else f"{args.only}-summary.json"
    (args.out/report_name).write_text(json.dumps(result,indent=2)+"\n")
    print("PASS sample badge and browser",result,flush=True)


if __name__=="__main__":
    main()
