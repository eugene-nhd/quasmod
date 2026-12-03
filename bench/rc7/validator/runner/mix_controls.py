#!/usr/bin/env python3
"""Test MASTER FX encoder settings and TRACK ROUTING edits in the candidate ColdFire image."""
import argparse
import hashlib
import json
import os
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

SUITE = "matrix-mix-controls"
TRACKS = 16
# The page's E, F, G, D and H encoders, verified against the setter and live sound.
FIELDS = (("delay", 4, 86), ("reverb", 5, 87), ("chorus", 6, 88),
          ("srr_post_filter", 3, 97), ("overdrive_post_filter", 7, 99))


def mix_id(mask):
    return "fx-" + "-".join(f"{name}-{(mask >> bit) & 1}" for bit, (name, _, _) in enumerate(FIELDS))


def route_id(source, target):
    return f"routing-keys-{source + 1:02}-to-{target + 1:02}"


def expected_case_ids():
    return ([mix_id(i) for i in range(32)] + ["chain-" + mix_id(i) for i in range(32)] +
            [route_id(src, dst) for src in range(TRACKS) for dst in range(TRACKS) if src != dst] +
            ["routing-uart-same-group", "routing-uart-cross-group", "fx-routing-return"])


def require(ok, message):
    if not ok:
        raise ValueError(message)


class MixControls:
    def __init__(self, args, built):
        from emu_encoder_trace import guest
        from emu_slides_paths import key
        from emu_v0647_locks import prepare
        from unicorn import UC_HOOK_CODE
        self.key = key
        self.guest = guest
        self.layout = json.loads((args.source / "src/dnfw/mods/waverider_code.json").read_text())["layout"]
        stock = Path(os.environ["DT2_MAIN_IMG"]).resolve()
        self.m, self.panel = prepare(SimpleNamespace(stock=stock, main=built, snapshot=args.snapshot,
                                                     png_dir=args.json.parent / "mix-screens"))
        self.faults = []
        self.m.uc.hook_add(UC_HOOK_CODE, lambda _, va, *rest: self.faults.append(va),
                           begin=0x4011EA6A, end=0x4011EA6A)
        self.m.flush()
        self.panel.settle(4_000_000)
        self.tap(5)
        self.sound = self.m.long(0x800052a0) + 52
        require(self.m.read(0x42431A6C, 1) == b"\x00", "panel must start on track one")
        self.event = self.m.alloc(24)
        self.route_view = None
        self.route_index = None
        self.before_open = None
        self.chain_record = None

    def tap(self, code):
        self.panel.tap(self.key(code), after=8_000_000)

    def cells(self, track=0):
        base = self.sound + 1163 * track + 20
        return [self.m.word(base + 2 * slot) for _, _, slot in FIELDS]

    def all_words(self, track=0):
        return struct.unpack(">100H", self.m.read(self.sound + 1163 * track + 20, 200))

    def screen(self):
        frames = self.panel.capture.frames
        require(bool(frames), "no OLED frame")
        return hashlib.sha256(bytes(frames[-1])).hexdigest()

    def configure(self, mask, connected=False):
        if connected and self.chain_record is None:
            self.enter_chain()
        other_before = [self.all_words(t) for t in range(1, TRACKS)]
        before = self.all_words()
        turns = 0
        for bit, (name, enc, _) in enumerate(FIELDS):
            want = bool(mask & (1 << bit))
            for i in range(33):
                if bool(self.cells()[bit]) == want:
                    break
                require(i < 32, f"{name} failed to turn {'on' if want else 'off'}")
                self.m.pc = self.panel.panelin.encoder(self.m.m, self.panel.profile, enc, 96 if want else -96)
                self.panel.settle(3_000_000)
                turns += 1
        self.panel.settle(3_000_000)
        values = self.cells()
        require(all(bool(v) == bool(mask & (1 << i)) for i, v in enumerate(values)), f"wrong setting: {values}")
        require(all(v in (0, 256) for v in values[-2:]), f"invalid pre/post filter enum {values}")
        after = self.all_words()
        target_slots = {slot for _, _, slot in FIELDS}
        require(all(before[i] == after[i] for i in range(100) if i not in target_slots),
                "an unrelated sound parameter changed")
        require(other_before == [self.all_words(t) for t in range(1, TRACKS)], "another track's sound changed")
        result = {"words": values, "panel_turns": turns, "oled_sha256": self.screen()}
        if connected:
            graph, record = self.chain_record
            require(self.expect_graph(graph) == record, "editing FX changed the route packet")
            result["route_packet_sha256"] = record[2]
        return result

    def read(self, name):
        return self.m.long(self.layout[name])

    def open_route(self):
        if self.route_view is not None:
            return
        before = self.read("rt_yes_opens")
        self.before_open = self.cells()
        self.tap(10)
        view = self.read("rt_view")
        require(view and self.read("rt_yes_opens") == before + 1, "YES from MASTER FX failed to open TRACK ROUTING")
        self.route_index = self.read("rt_pat_cur")
        require(0 <= self.route_index < 128, "invalid route pattern")
        self.route_view = view

    def handler(self, track, down):
        self.m.write(self.event + 12, struct.pack(">II", 25 + track, int(down)))
        answer = self.guest(self.m, self.layout["rt_key"], self.route_view, self.event)
        require(answer == 1, f"route menu did not consume track {track + 1}")

    def uart(self, track, down):
        channel, bit = self.key(25 + track)
        if down:
            self.held[channel] = self.held.get(channel, 0) | (1 << bit)
        else:
            self.held[channel] = self.held[channel] & ~(1 << bit)
        self.m.pc = self.panel.panelin.buttons(self.m.m, self.panel.profile, channel, self.held[channel])
        self.panel.settle(3_000_000)

    def expect_graph(self, masks, *, before_edit=False):
        expected = struct.pack(">16H", *masks)
        require(self.m.read(self.layout["rt_mask"], 32) == expected, "UI routing mask differs")
        require(self.m.read(self.layout["rt_pat"] + 32 * self.route_index, 32) == expected,
                "pattern routing mask differs")
        half = self.read("rt_cur")
        require(half in (0, 1), "invalid routing packet index")
        data = self.m.read(self.layout["rt_words"] + 60 * half, 60)
        words = struct.unpack(">15I", data)
        gen = self.read("rt_gen")
        # An empty A01 snapshot has not published a packet until its first route edit.
        if before_edit and gen == 0 and half == 0 and not any(masks) and not any(words):
            return gen, half, None
        require(words[0] == (0x52540000 | (gen & 65535)) and words[-1] == sum(words[:-1]) & 0xffffffff,
                "invalid routing packet generation or checksum")
        require([words[1 + i // 2] >> (16 * (i % 2)) & 65535 for i in range(TRACKS)] == masks,
                "published routing packet has different edges")
        order = [words[9 + i // 4] >> (8 * (i % 4)) & 255 for i in range(TRACKS)]
        require(set(order) == set(range(TRACKS)), "invalid topological order")
        for src, mask in enumerate(masks):
            require(all(order.index(src) < order.index(dst) for dst in range(TRACKS) if mask & (1 << dst)),
                    "a destination precedes its source")
        return gen, half, hashlib.sha256(data).hexdigest()

    def add_remove(self, src, dst, physical=False):
        self.open_route()
        self.held = {}
        send = self.uart if physical else self.handler
        empty = [0] * TRACKS
        before, base_half, _ = self.expect_graph(empty, before_edit=True)
        send(src, True)
        require(self.read("rt_held") == src, "source key not held")
        try:
            send(dst, True)
            send(dst, False)
            graph = empty.copy()
            graph[src] = 1 << dst
            added, half, add_packet = self.expect_graph(graph)
            require(added == (before + 1) & 0xffffffff and half != base_half, "adding route did not publish once")
            send(dst, True)
            send(dst, False)
            removed, half, remove_packet = self.expect_graph(empty)
            require(removed == (added + 1) & 0xffffffff and half == base_half, "removing route did not publish once")
        finally:
            send(src, False)
        require(self.read("rt_held") == 0xffffffff, "source still held after release")
        return {"added_packet_sha256": add_packet, "removed_packet_sha256": remove_packet}

    def enter_chain(self):
        self.open_route()
        graph = [0] * TRACKS
        self.expect_graph(graph)
        self.held = {}
        for src, dst in ((0, 8), (8, 15)):
            self.uart(src, True)
            self.uart(dst, True)
            self.uart(dst, False)
            self.uart(src, False)
            graph[src] = 1 << dst
            record = self.expect_graph(graph)
        self.tap(12)
        self.route_view = None
        require(self.cells() == self.before_open, "creating a chain changed the FX settings")
        self.chain_record = (graph, record)

    def close(self):
        self.open_route()
        self.tap(12)
        before = self.read("rt_shortcuts")
        self.tap(5)
        require(self.read("rt_shortcuts") == before + 1, "second FX press failed to reopen the screen")
        self.tap(12)
        require(self.cells() == self.before_open, "FX settings changed during route editing")
        return {"oled_sha256": self.screen(), "retained_fx_words": self.cells()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "build", "snapshot", "image", "json"):
        ap.add_argument("--" + key, type=Path, required=True)
    args = ap.parse_args()
    args.source = args.source.resolve()
    sys.path[:0] = [str(args.source / "scripts"), str(args.source / "src"), str(args.source)]
    args.json.parent.mkdir(parents=True, exist_ok=True)
    results = {}
    report = dict(schema=1, suite=SUITE, run_id=os.environ.get("RUN_ID", "local"), firmware_sha256="",
                  cases=results, bounds="Binary on/off sends, two pre/post positions, on a disconnected track and the 1→9→16 chain. Each individual directed edge added and removed.")
    try:
        from dnfw.cli.files import read_image
        from dnfw.firmware.load import load
        image = read_image(args.image)
        report["firmware_sha256"] = hashlib.sha256(image).hexdigest()
        built = args.build / "section_3_MAIN_OS.bin"
        require(load(image).container.find(3).unpack() == built.read_bytes(), "section differs from the input SysEx")
        rig = MixControls(args, built)
        def run(cid, fn, *items):
            try:
                row = fn(*items)
                require(not rig.faults, f"firmware EXCEPTION reporter entered: {rig.faults[:2]}")
                results[cid] = {"ok": True, **row}
            except Exception as exc:
                results[cid] = {"ok": False, "error": str(exc)}
                print("FAIL", cid, exc, flush=True)
        # Gray-code order minimizes knob turns while visiting every combination.
        for n in range(32):
            mask = n ^ (n >> 1)
            run(mix_id(mask), rig.configure, mask)
        for src in range(TRACKS):
            for dst in range(TRACKS):
                if src != dst:
                    run(route_id(src, dst), rig.add_remove, src, dst)
        run("routing-uart-same-group", rig.add_remove, 3, 5, True)
        run("routing-uart-cross-group", rig.add_remove, 15, 0, True)
        for n in range(32):
            mask = n ^ (n >> 1)
            run("chain-" + mix_id(mask), rig.configure, mask, True)
        run("fx-routing-return", rig.close)
    except (Exception, SystemExit) as exc:
        report["error"] = str(exc)
    ok = set(results) == set(expected_case_ids()) and all(x["ok"] for x in results.values())
    report["ok"] = ok
    args.json.write_text(json.dumps(report, indent=1) + "\n")
    print(f"MASTER FX and TRACK ROUTING: {sum(x['ok'] for x in results.values())}/{len(expected_case_ids())} passed",
          report.get("error", ""), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
