"""0.648-t16: FX-DYNAMIX against the Monomachine, all 180 cases (test/data/t16/dynamix_cases.json).

1. Where the records are (the Monomachine OS 1.32B DSP code's own output on the 180 cases, made by its emulator:
   never in this repository; --records), research/mnmfx/dynamix_ref.py is held to them word for word, every
   block's 32 output words and its state.
2. The DSL (dnfw.mfx2.dynamix, run mode, 44.1 kHz, the chip's +-1) against that model on every case: the SNR of the
   model's output over the difference, at each case's floor (test_t16_dynamix.FLOORS), and the smoothed gain's
   largest difference.

    python3 scripts/t16_dynamix_ref.py [--records RUN1.res] [--json OUT]   exit 0 when every check holds
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "research" / "mnmfx"))
sys.path.insert(0, str(ROOT / "test"))

import dynamix_ref as R                 # noqa: E402
import dyncases                         # noqa: E402
import test_t16_dynamix as T            # noqa: E402
from dnfw.mnm import rom                # noqa: E402


def records(path):
    res, cur = {}, None
    for line in open(path):
        p = line.split()
        if p[0] == "case":
            cur = p[1]
            res[cur] = {"blk": {}, "st": {}}
        elif p[0] == "blk":
            res[cur]["blk"][int(p[1])] = [int(w, 16) for w in p[2:]]
        elif p[0] == "st":
            res[cur]["st"][int(p[1])] = [int(w, 16) for w in p[2:]]
    return res


def model_vs_records(res) -> tuple[int, int, list[str]]:
    tabs = R.Tables(rom.words)
    blocks, bad = 0, []
    for c in T.CASES.values():
        d = R.Dynamix(tabs)
        words = dyncases.render(c["sig"], c["nblocks"])
        kn = {int(b): v for b, v in c["knobs"].items()}
        k, g = None, res.get(c["name"])
        if g is None:
            bad.append(f"{c['name']}: no record")
            continue
        for b in range(c["nblocks"]):
            k = kn.get(b, k)
            out = d.block(words[32 * b:32 * b + 32], k)
            st = [d.g & 0xFFFFFF, d.t & 0xFFFFFF, (d.lv >> 24) & 0xFFFFFF, d.lv & 0xFFFFFF]
            blocks += 1
            if out != g["blk"].get(b) or st != g["st"].get(b):
                bad.append(f"{c['name']} block {b}")
                break
    return len(T.CASES), blocks, bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--records", type=pathlib.Path, default=None)
    ap.add_argument("--json", type=pathlib.Path, default=None)
    a = ap.parse_args(argv)
    if not rom.available():
        print("the owner's Monomachine OS is not here (dnfw.mnm.rom): cannot run")
        return 1
    checks, report = {}, {}
    t0 = time.time()
    if a.records:
        n, blocks, bad = model_vs_records(records(a.records))
        report["model_vs_records"] = {"cases": n, "blocks": blocks, "differ": bad}
        checks[f"the model (research/mnmfx/dynamix_ref.py) is the Monomachine's code word for word: {n} cases, "
               f"{blocks:,} blocks, outputs and state ({len(bad)} differ{': ' + ', '.join(bad[:4]) if bad else ''})"] = not bad
        print(f"model vs records: {n} cases, {blocks:,} blocks, {len(bad)} differ ({time.time() - t0:.0f} s)", flush=True)
    rows = []
    for name, c in T.CASES.items():
        snr, gerr, steps, rms_db, peak_db = T.run_case(c, full=True)
        floor = T.FLOORS.get(name, T.FLOOR)
        rows.append({"name": name, "snr_db": round(snr, 2), "floor_db": floor, "gain_err": gerr, "steps": steps,
                     "err_rms_dbfs": round(rms_db, 1), "err_peak_dbfs": round(peak_db, 1), "ok": snr >= floor})
    rows.sort(key=lambda r: r["snr_db"])
    under = [r for r in rows if not r["ok"]]
    med = rows[len(rows) // 2]["snr_db"]
    checks[f"the DSP code (its DSL run) is the model on all {len(rows)} cases at 44.1 kHz, each at its floor "
           f"(lowest {rows[0]['snr_db']} dB {rows[0]['name']}, median {med} dB; "
           f"{len(under)} under{': ' + ', '.join(r['name'] for r in under[:4]) if under else ''})"] = not under
    rms, peak = max(rows, key=lambda r: r["err_rms_dbfs"]), max(rows, key=lambda r: r["err_peak_dbfs"])
    checks[f"on every case the difference itself at most {T.ERR_RMS_DBFS} dB FS rms and {T.ERR_PEAK_DBFS} dB FS peak "
           f"(worst {rms['err_rms_dbfs']} dB FS {rms['name']}; {peak['err_peak_dbfs']} dB FS {peak['name']})"] = (
        rms["err_rms_dbfs"] <= T.ERR_RMS_DBFS and peak["err_peak_dbfs"] <= T.ERR_PEAK_DBFS)
    steps = max(r["steps"] for r in rows)
    checks[f"an MnM block costs at most 2,050 steps of the DSL's run ({steps})"] = steps <= 2050
    report["cases"] = rows
    print(f"DSL vs model: {len(rows)} cases ({time.time() - t0:.0f} s); lowest:")
    for r in rows[:14]:
        print(f"  {r['snr_db']:8.2f} dB (floor {r['floor_db']:5.1f})  difference rms {r['err_rms_dbfs']:6.1f} dB FS, "
              f"peak {r['err_peak_dbfs']:6.1f} dB FS  gain err {r['gain_err']:.2e}  {r['name']}")
    for k, v in checks.items():
        print(f"  {'ok  ' if v else 'FAIL'}  {k}")
    if a.json:
        a.json.write_text(json.dumps({"checks": checks, **report}, indent=1))
    ok = all(checks.values())
    print(f"\n  T16 DYNAMIX reference: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
