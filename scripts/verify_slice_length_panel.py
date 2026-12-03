"""Check SRC LEN on the exact ColdFire frame that starts manual and sequenced notes."""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from dnfw.sampler import machines as sm
from emu_coupled import Coupled, SENTINEL
from emu_fine_seq import KIT, PAT_LENGTH, SEQ_PATTERN, STRIDE, TRACK_CUR, UI_TRACK
from emu_live_record import FRAME_VOICE_TRACKS, NOTE_ON_MASK
from emu_slides_paths import key
from emulib.live_record_machine import select_machine

TRACK = 3
LEN_SLOT = sm.RECORDS[sm.SLEN_REC][0]
SLICE_SLOT = sm.RECORDS[sm.SLICE_REC][0]
LOCK_GET = 0x40037C52


def capture(args, name):
    layout = json.loads(args.layout.read_bytes())["layout"]
    c = Coupled(str(args.build), str(args.snapshot), str(args.stock), dsp=False,
                png_dir=str(args.json.parent / "panel-images"))
    m, p = c.machine, c.panel
    masks = [0] * 8
    hits = []
    sound = c.long(KIT) + 52 + STRIDE * TRACK

    def advance(n):
        for _ in range(n):
            if not c.period(ui=7000):
                raise AssertionError(c.halt)
            frame = c.last_frame
            triggered = struct.unpack_from(">H", frame, NOTE_ON_MASK)[0]
            owners = struct.unpack_from(">16H", frame, FRAME_VOICE_TRACKS)
            for voice, owner in enumerate(owners):
                if owner == TRACK and triggered & (1 << voice):
                    offset = 218 + 146 * voice + 2 * (LEN_SLOT - 25)
                    hits.append({"block": c.blocks, "voice": voice, "step": c.read(TRACK_CUR + TRACK, 1)[0],
                                 "wire": struct.unpack_from(">H", frame, offset)[0]})

    def edge(code, down):
        row, bit = key(code)
        if down:
            masks[row] |= 1 << bit
        else:
            masks[row] &= ~(1 << bit)
        m.pc = p.panelin.buttons(m.m, p.profile, row, masks[row])
        p.settle(2_000_000)
        advance(1)

    def tap(code):
        edge(code, True)
        edge(code, False)

    def dial(encoder, slot, target):
        addr = sound + 20 + 2 * slot
        for _ in range(160):
            current = m.word(addr)
            if current == target:
                return
            m.pc = p.panelin.encoder(m.m, p.profile, encoder, 1 if target > current else -1)
            p.settle(1_500_000)
            advance(1)
        raise AssertionError(f"{name} encoder {encoder}: expected {target} got {m.word(addr)}")

    p.settle(3_000_000)
    edge(16, True)
    tap(25 + TRACK)
    edge(16, False)
    assert c.read(UI_TRACK, 1)[0] == TRACK
    tap(3)
    select_machine(c, layout, TRACK, name)
    tap(2)
    dial(4, SLICE_SLOT, 4 << 8)  # start at slice 2
    c.poke(c.long(SEQ_PATTERN) + PAT_LENGTH, struct.pack(">H", 2))
    rows = []
    for length in (1, 3, 6, 1):
        target = (length - 1) << 9
        dial(5, LEN_SLOT, target)
        hits.clear()
        edge(25 + TRACK, True)
        advance(8)
        edge(25 + TRACK, False)
        advance(5)
        rows.append({"length": length, "target": target, "hits": list(hits),
                     "ok": bool(hits) and all(hit["wire"] == target for hit in hits)})
    # Two real note trigs and adjacent, opposite parameter locks on the same lane.
    tap(19)
    tap(25)
    tap(26)
    targets = []
    for step, length in enumerate((3, 6)):
        edge(25 + step, True)
        for _ in range(90):
            word, pc = c.call(LOCK_GET, 0, sm.SLEN_REC, step)
            if pc != SENTINEL:
                raise AssertionError(f"Could not read step {step + 1}")
            if word != 0xffffffff and (word >> 9) + 1 == length:
                targets.append(word)
                break
            delta = 8 if word == 0xffffffff or (word >> 9) + 1 < length else -8
            m.pc = p.panelin.encoder(m.m, p.profile, 5, delta)
            p.settle(1_500_000)
            advance(1)
        else:
            raise AssertionError(f"Could not set {name} step {step + 1} LEN to {length}, last raw {word}")
        edge(25 + step, False)
        assert c.call(LOCK_GET, 0, sm.SLEN_REC, step) == (targets[-1], SENTINEL)
    tap(19)
    hits.clear()
    tap(20)
    for _ in range(1100):
        if len(hits) >= 3:
            break
        advance(1)
    replay = list(hits)
    tap(21)
    replay_ok = ({hit["step"] for hit in replay} == {0, 1} and len(replay) >= 3 and
                 all(hit["wire"] == targets[hit["step"]] for hit in replay))
    faults = c.faults()
    return {"main_sha256": hashlib.sha256(c.sec3).hexdigest(), "manual": rows, "sequencer": replay, "locks": targets,
            "sequencer_ok": replay_ok, "faults": faults, "halt": c.halt,
            "ok": all(row["ok"] for row in rows) and replay_ok and not faults and not c.halt}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("build", "layout", "stock", "snapshot", "json"):
        parser.add_argument("--" + field, required=True, type=Path)
    parser.add_argument("--machine", choices=("SLICE", "GRID"), action="append")
    args = parser.parse_args()
    args.json.parent.mkdir(parents=True, exist_ok=True)
    cases = {}
    for name in args.machine or ("SLICE", "GRID"):
        try:
            cases[name] = capture(args, name)
        except Exception as error:
            cases[name] = {"ok": False, "error": repr(error)}
        print(name, json.dumps(cases[name]), flush=True)
    ok = all(row["ok"] for row in cases.values())
    args.json.write_text(json.dumps({"ok": ok, "cases": cases}, indent=2) + "\n")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
