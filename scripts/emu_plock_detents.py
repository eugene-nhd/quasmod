"""0.648-t18 (owner, 2026-12-11: "Ensure encoder detent accuracy when parameter locking as well"): a knob turned one
detent at a time with a trig held in GRID RECORDING (the step's parameter lock) moves the lock as the same turn moves
the knob's own value with no trig held: up and down, slowly and fast, from the same start, nothing passed over,
nothing gone twice, no fine drift.

Each case is a machine (MACHINE SEL's commit, emulib.live_record_machine.select_machine) or a Monomachine effect in
the FLTR slot (mfx_filter_commit) on track 2, a page (SRC, FLTR or FLTR page 2) and an encoder (0..7 = A..H). The
ColdFire alone (emu_coupled.Coupled, dsp=False), through the panel, two runs from the same snapshot that differ only
in the trig held:
  - TRACK: the knob turned; after each detent the sound's 101 words: the slot it moves (found, not assumed) and its
    value.
  - LOCK: RECORD (GRID RECORDING), [TRIG 5] tapped (a trig on step 5), [TRIG 5] held, the knob turned the same
    detents; after each detent the pattern's lock table (80 records of 258 bytes: the slot and the track, then 128
    big-endian words, 0xFFFF unset; emu_fine_seq.py, slide.c): step 5's value for that slot and track. The sound's
    own value must not move.
The turn: TURNS (8 detents up, 16 down, 8 up, a detent every 1.2 M instructions of the UI; then the same every
0.12 M, the encoder's speed-up). Every case: the knob moves one slot; the lock is in that slot, the track's, made on
the first detent at the knob's value; while the knob rests at the start the lock stays put; the sound's own value
does not move while locking; the lock moves only the way the knob turns, slow and fast; no fault. The slow turn
(judge_series): the lock steps only by the knob's own step sizes and after every detent it is where the knob itself
lands (within a detent, the same values in the same order; see near()), except DTIM (FINE_LOCK). The stock control
(STOCK_SAME: FM Tone's A..H) also on the stock OS: the knob lands as on stock, the lock where stock's own knob
lands. (Found 2026-12-11: 0.648-T2's first-detent lock read the held step's lock with the step and the id swapped,
so every detent the scaler held back moved the lock one fine step; fixed in csrc/slides/slide.c. The stock OS's own
lock drops the first step after a trig is held, making the lock instead: ours is not held to that.)

    PY -u scripts/emu_plock_detents.py --build B.syx --json OUT.json [--case SPEC ...] [--jobs N]
SPEC: MACHINE:PAGE:ENC, MACHINE a name of live_record_machine.MACHINE_TYPES or fx:<filter id>, PAGE SRC, FLTR or
FLTR2. Without --case, CASES (the gate's list).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]

KIT, STRIDE = 0x800052A0, 1163
SEQ_PATTERN, PAT_LENGTH = 0x42C5A9A0, 122196
LOCK_TABLE, RECORDS, RECORD_BYTES = 97872, 80, 258
K_RECORD, K_TRK, K_TRIG1 = 19, 16, 25
PAGES = {"SRC": ((0, 1), 1), "FLTR": ((0, 2), 1), "FLTR2": ((0, 2), 2)}
TRACK, STEP = 1, 4                     # track 2; step 5
TURNS = ((1, 8), (-1, 16), (1, 8))
PACES = (("slow", 1_200_000), ("fast", 120_000))

# the gate's list: every knob T18 adds or sits beside (MnM Delay's eight and SRR), GND-SIN's and GND-NOIS's (T17,
# their logo T18's), and a stock control (FM Tone's A..H on SRC, the Multi-Mode filter's E) the others are held to
_MDLY = 12
WOFS = ("fx:11:FLTR:7", "fx:14:FLTR:7")
STOCK_SAME = tuple(f"FM Tone:SRC:{e}" for e in range(8))
SAMPLE_D = tuple(f"{name}:SRC:3" for name in ("ONESHOT", "WERP", "STRETCH", "REPITCH", "GRID", "SLICE"))
# T23. Do not wait for an event before injecting the next turn. Doing so
# conceals lost reversals in the stock panel accumulator. Expected slots
# include the opening turn and T8's carry at one slot per four counts.
SAMPLE_TURNS = (1, 1, 1, 1, 1, 1, 4, 8, -1, -1, -1, -1, -1, -4, -8, 1, -1, 4, -4, 4)
SAMPLE_SLOTS = (4, 5, 5, 5, 5, 6, 7, 9, 8, 8, 8, 8, 7, 6, 4, 5, 4, 5, 4, 5)
CASES = (list(STOCK_SAME) + ["fx:0:FLTR:4"]
         + [f"fx:{_MDLY}:FLTR:{e}" for e in range(8)] + [f"fx:{_MDLY}:FLTR2:0"]
         + ["GND-SIN:SRC:7"] + [f"GND-NOIS:SRC:{e}" for e in (0, 1, 2, 7)] + list(WOFS) + list(SAMPLE_D))


def parse(spec: str):
    parts = spec.split(":")
    if parts[0] == "fx":
        return ("fx", int(parts[1])), parts[2], int(parts[3])
    return ("machine", parts[0]), parts[1], int(parts[2])


def run(build, stock, snapshot, spec, lock):
    import gc
    from contextlib import ExitStack
    from emu_coupled import Coupled

    # A pool process handles many complete guests. Retire the monitor and
    # guest callbacks even when an assertion or an emulator call fails.
    c = Coupled(str(build), str(snapshot), str(stock), verbose=False, dsp=False)
    try:
        with ExitStack() as cleanup:
            cleanup.callback(c.watchdog())
            return _run(c, spec, lock, cleanup)
    finally:
        del c
        gc.collect()


def _run(c, spec, lock, cleanup):
    from emu_coupled import SENTINEL
    from emulib.live_record_machine import select_machine
    (kind, what), page, enc = parse(spec)
    layout = (json.loads((ROOT / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
              if c.sec3 != c.stock3 else {})                    # the stock OS: stock's own commit
    P = c.panel.panelin
    key = lambda code: divmod(code - 1, 8)                       # noqa: E731

    def press(code):
        c.machine.pc = P.press(c.machine.m, c.panel.profile, *key(code))
        c.periods(2)

    def release(code):
        c.machine.pc = P.release(c.machine.m, c.panel.profile, *key(code))
        c.periods(2)

    def tap(code):
        press(code)
        release(code)

    def call(fn, *args):
        r, pc = c.call(fn, *args)
        if pc != SENTINEL:
            raise RuntimeError(f"{spec}: guest call {fn:#x} stopped at {pc:#x}")
        return r

    snd = c.long(KIT) + 52 + STRIDE * TRACK
    pat = c.long(SEQ_PATTERN)

    def vals():
        return list(struct.unpack(">101H", c.read(snd + 0x14, 202)))

    def locks():
        raw = c.read(pat + LOCK_TABLE, RECORDS * RECORD_BYTES)
        out = {}
        for pos in range(0, len(raw), RECORD_BYTES):
            if raw[pos + 1] == TRACK and raw[pos] != 0xFF:
                w = struct.unpack_from(">H", raw, pos + 2 + 2 * STEP)[0]
                if w != 0xFFFF:
                    out[raw[pos]] = w
        return out

    c.poke(pat + PAT_LENGTH, struct.pack(">H", 16))
    c.periods(4)
    press(K_TRK)
    tap(K_TRIG1 + TRACK)
    release(K_TRK)
    c.periods(4)
    if kind == "machine":
        select_machine(c, layout, TRACK, what)
    else:
        owner = call(0x4018A97A)
        call(layout["mfx_filter_commit"], owner + 0xF4, TRACK, what, 1, 1)
    c.periods(8)
    pkey, n = PAGES[page]
    for _ in range(n):
        c.panel.tap(pkey)
        c.periods(4)
    rep = {"spec": spec, "mode": "lock" if lock else "track", "type": c.read(snd + 0xDE, 1)[0],
           "filter": c.read(snd + 0xDF, 1)[0], "steps": []}
    if lock:
        tap(K_RECORD)
        tap(K_TRIG1 + STEP)
        rep["locks_before"] = {str(k): v for k, v in locks().items()}
        press(K_TRIG1 + STEP)
    v0 = vals()
    rep["start"] = v0
    rep["wofs_endpoints"] = []
    if spec in SAMPLE_D:
        from unicorn import UC_HOOK_CODE, m68k_const as K

        c.periods(6 if lock else 16)
        c.panel.use_uart_priority()
        entry = c.long(0x4002F180)
        received = entry + c.read(entry, 256).index(bytes.fromhex("4eb940001928588f")) + 6
        packets = []

        def on_receive(uc, pc, size, user):
            addr = uc.reg_read(K.UC_M68K_REG_D0)
            if addr:
                item = c.read(addr, 9)
                if item[0] == 1 and item[4:8] == bytes.fromhex("00000004"):
                    packets.append(struct.unpack(">b", item[8:])[0])

        def sample():
            values = vals()
            return {"track": values[43], "locks": locks(),
                    "other": [i for i in range(101) if i != 43 and values[i] != v0[i]]}

        hook = c.uc.hook_add(UC_HOOK_CODE, on_receive, begin=received, end=received)
        cleanup.callback(c.uc.hook_del, hook)
        c.machine.flush()
        rep["before"] = sample()
        rep["packets"] = packets
        for delta in SAMPLE_TURNS:
            c.machine.pc = P.encoder(c.panel.receiver, c.panel.profile, enc, delta)
            if not c.periods(1, ui=1_200_000):
                raise RuntimeError(f"{spec}: {c.halt}")
            rep["steps"].append(sample())
        if not c.periods(6):
            raise RuntimeError(f"{spec}: {c.halt}")
        rep["settled"] = sample()
        if lock:
            release(K_TRIG1 + STEP)
            tap(K_RECORD)
        rep["released"] = sample()
        rep["faults"], rep["halt"] = c.faults(), c.halt
        return rep
    for pace, gap in PACES:
        for sign, count in TURNS:
            for _ in range(count):
                c.machine.pc = P.encoder(c.machine.m, c.panel.profile, enc, sign)
                c.panel.settle(gap)
                c.periods(1)
                v = vals()
                row = {"pace": pace, "sign": sign, "moved": {str(s): v[s] for s in range(101) if v[s] != v0[s]}}
                if lock:
                    row["locks"] = {str(k): w for k, w in locks().items()}
                rep["steps"].append(row)
            c.periods(6)
            if spec in WOFS:
                rep["wofs_endpoints"].append(locks().get(69) if lock else vals()[69])
    if lock:
        release(K_TRIG1 + STEP)
        tap(K_RECORD)
    rep["faults"] = c.faults()
    rep["halt"] = c.halt
    return rep


def series(rep, slot):
    start = rep["start"][int(slot)]
    if rep["mode"] == "track":
        return [r["moved"].get(slot, start) for r in rep["steps"]]
    return [r.get("locks", {}).get(slot) for r in rep["steps"]]


def path(xs):
    """the values a series visits, each once per stay"""
    out = []
    for v in xs:
        if not out or v != out[-1]:
            out.append(v)
    return out


def near(a, b):
    """Within one detent of each other: at every detent each series' value is one the other holds within a detent
    of it, and both visit the same values in the same order (the last may be one step on at the very end). Measured
    2026-12-11: the emulator's clock is its instruction count, so two runs' detents meet the 60 Hz tick a little
    differently and the same knob, stock's own, lands a detent earlier or later from run to run, never further."""
    n = len(a)
    if n != len(b) or None in a or None in b:
        return False
    for i in range(n):
        lo, hi = max(0, i - 1), min(n, i + 2)
        if a[i] not in b[lo:hi] and b[i] not in a[lo:hi]:
            return False
    pa, pb = path(a), path(b)
    return pa == pb or pa[:-1] == pb or pb[:-1] == pa


def sizes(xs):
    return {abs(y - x) for x, y in zip(xs, xs[1:]) if x is not None and y is not None and y != x}


SLOW = sum(n for _, n in TURNS)                  # the slow pace's detents, first in every run
# MnM Delay's DTIM: FR-03 (mfx_dtim_control.h) moves the live knob one delay row a detent while a held step keeps
# stock's full 8.8 lock word, by design; DTIM is never changed. Its lock is held to the rules that do not compare it
# with the knob.
FINE_LOCK = {"fx:12:FLTR:0"}


def judge_series(spec, tv, lv, signs, start, st=None):
    """the rules on the values after every detent: TV the knob's own (no trig held), LV the lock's, ST the stock OS's
    knob (None: no stock run). The fast pace (after SLOW) is held to direction only: the emulator's clock is its
    instruction count, and a fast turn's speed-up lands differently from run to run, stock's own knob included
    (measured 2026-12-11: the stock Multi-Mode knob two to four values apart between the build and stock in the fast
    turn, its lock the same on both)."""
    facts, wrong_way = {}, []
    prev = start
    for i, (v, sg) in enumerate(zip(lv, signs)):
        if v is None or (v - prev) * sg < 0:
            wrong_way.append(i)
        prev = v if v is not None else prev
    rest = 0
    while rest < len(tv) and tv[rest] == tv[0]:
        rest += 1
    facts["the lock is made on the first detent, at the knob's value"] = bool(lv) and lv[0] == tv[0]
    facts["while the knob rests at the start (less a detent) the lock stays put"] = all(v == lv[0] for v in lv[:max(0, rest - 1)])
    facts["the lock moves only the way the knob turns, after every detent"] = not wrong_way
    facts["the knob moved, and the lock"] = len(set(tv)) > 1 and len(set(lv)) > 1
    if spec not in FINE_LOCK:
        facts["slow: the lock steps only by the knob's own steps (no fine drift)"] = sizes(lv[:SLOW]) <= sizes(tv[:SLOW])
        facts["slow: after every detent the lock is where the knob lands, within a detent, the same values in order"] = \
            near(lv[:SLOW], tv[:SLOW])
    if st is not None:
        facts["slow: the knob lands as on the stock OS, within a detent, by the same steps"] = (
            near(tv[:SLOW], st[:SLOW]) and sizes(tv[:SLOW]) == sizes(st[:SLOW]))
        facts["slow: the lock lands where the stock OS's own knob lands, within a detent"] = near(lv[:SLOW], st[:SLOW])
    return facts, wrong_way


def judge(track, lock, stock=None, spec=""):
    """-> (ok, facts, detail)"""
    slots = sorted({s for r in track["steps"] for s in r["moved"]}, key=int)
    lslots = sorted({s for r in lock["steps"] for s in r.get("locks", {})}, key=int)
    facts = {"the knob moves one slot": len(slots) == 1,
             "the lock is that slot's, the track's": lslots == slots,
             "the sound's value held while locking": not any(r["moved"] for r in lock["steps"]),
             "no fault": not track["faults"] and not lock["faults"] and not track["halt"] and not lock["halt"]}
    tv, lv, wrong_way = [], [], []
    if len(slots) == 1:
        s = slots[0]
        tv, lv = series(track, s), series(lock, s)
        st = None
        if stock is not None:
            st = series(stock[0], s)
            facts["the stock OS's runs: no fault"] = not stock[0]["faults"] and not stock[0]["halt"] and not stock[1]["faults"]
        more, wrong_way = judge_series(spec, tv, lv, [r["sign"] for r in lock["steps"]], track["start"][int(s)], st)
        facts.update(more)
    endpoints = {}
    if spec in WOFS:
        # With three counts per whole step, rounded to nearest, the net
        # cumulative counts +8, -8, 0 must give +3, -3, 0 at BOTH paces.
        expected = [x << 8 for x in (67, 61, 64)] * 2
        endpoints = {"live": track.get("wofs_endpoints"), "held": lock.get("wofs_endpoints")}
        facts["WOFS selected filter, depth slot and neutral initial value"] = (
            slots == ["69"] and track["filter"] == lock["filter"] == parse(spec)[0][1]
            and track["start"][69] == lock["start"][69] == 64 << 8)
        facts["WOFS settled endpoints and reversals agree at both speeds"] = (
            endpoints["live"] == endpoints["held"] == expected)
    ok = all(facts.values())
    return ok, facts, {"slot": slots, "lock_slots": lslots, "track_values": tv, "lock_values": lv,
                       "wrong_way": wrong_way[:12], "wofs_endpoints": endpoints}


def judge_sample(t, lk, spec):
    from emulib.live_record_machine import MACHINE_TYPES

    machine = spec.split(":")[0]
    rows = (t, lk)
    expected = [i << 8 for i in SAMPLE_SLOTS]
    start = {"track": 4 << 8, "locks": {}, "other": []}
    live = [{"track": x, "locks": {}, "other": []} for x in expected]
    held = [{"track": 4 << 8, "locks": {43: x}, "other": []} for x in expected]
    facts = {
        "same sample machine and starting slot": all(r["spec"] == spec and r["type"] == MACHINE_TYPES[machine]
                                                     and r["before"] == start for r in rows),
        "all D packets in order": all(r["packets"] == list(SAMPLE_TURNS) for r in rows),
        "plain D changes only sample": t["steps"] == live,
        "held D changes only step 5 sample lock": lk["steps"] == held,
        "stable after drain and release": all(r["settled"] == r["released"] == path[-1]
                                              for r, path in zip(rows, (live, held))),
        "no processor faults": all(not r["faults"] and not r["halt"] for r in rows),
    }
    return {"spec": spec, "passed": all(facts.values()), "facts": facts, "slot": ["43"],
            "track_values": [s["track"] for s in t["steps"]],
            "lock_values": [s["locks"].get(43) if isinstance(s.get("locks"), dict) else None
                            for s in lk["steps"]],
            "packets": [r["packets"] for r in rows],
            "settled": [r["settled"] for r in rows], "released": [r["released"] for r in rows]}


def one(args):
    build, stock, snapshot, spec = args
    try:
        t = run(build, stock, snapshot, spec, False)
        lk = run(build, stock, snapshot, spec, True)
        if spec in SAMPLE_D:
            return judge_sample(t, lk, spec)
        ref = (run(stock, stock, snapshot, spec, False), run(stock, stock, snapshot, spec, True)) if spec in STOCK_SAME else None
        # (the stock OS's lock run is kept for the record, not judged: stock makes a held step's lock on the first
        # detent its scaler lets through and drops that detent's step, so its lock sits a whole value off the knob;
        # ours makes it on the first detent, at the knob's value: 0.648-T2's first-detent lock)
    except Exception as e:                      # noqa: BLE001  (a case that raises fails alone)
        return {"spec": spec, "passed": False, "error": f"{type(e).__name__}: {e}"}
    ok, facts, detail = judge(t, lk, ref, spec)
    out = {"spec": spec, "passed": ok, "facts": facts, **detail, "type": t["type"], "filter": t["filter"]}
    if ref is not None and len(detail["slot"]) == 1:
        out["stock_track_values"], out["stock_lock_values"] = series(ref[0], detail["slot"][0]), series(ref[1], detail["slot"][0])
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--build", required=True)
    p.add_argument("--stock", default=str(ROOT.parent / "Digitone_II_OS1.11.syx"))
    p.add_argument("--snapshot", default=str(ROOT.parent / "digikit/out/snapshots/dn2-1.11/ui800M-v014.snap"))
    p.add_argument("--case", action="append")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--json", required=True)
    a = p.parse_args()
    specs = a.case or CASES
    jobs = [(a.build, a.stock, a.snapshot, s) for s in specs]
    if a.jobs > 1:
        with ProcessPoolExecutor(max_workers=a.jobs) as pool:
            cases = list(pool.map(one, jobs))
    else:
        cases = [one(j) for j in jobs]
    for r in cases:
        bad = [k for k, v in r.get("facts", {}).items() if not v]
        print(f"  {'ok  ' if r['passed'] else 'FAIL'}  {r['spec']}: slot {r.get('slot')}"
              + (f"; {len(set(r['track_values']))} values over {len(r['track_values'])} detents" if r.get("track_values") else "")
              + (f"; NOT: {bad}" if bad else "") + (f"; {r['error']}" if "error" in r else "")
              + (f"; against the turn at detents {r['wrong_way']}" if r.get("wrong_way") else ""),
              flush=True)
    passed = bool(cases) and all(r["passed"] for r in cases)
    rep = {"build": a.build, "build_sha256": hashlib.sha256(pathlib.Path(a.build).read_bytes()).hexdigest(),
           "passed": passed, "cases": cases}
    pathlib.Path(a.json).write_text(json.dumps(rep, indent=1, default=str))
    print(f"plock detents: {'PASS' if passed else 'FAIL'} ({sum(r['passed'] for r in cases)} of {len(cases)} cases)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
