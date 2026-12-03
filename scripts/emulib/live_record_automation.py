"""Record two filter-cutoff moves through the panel and replay their DSP frame words."""
import json
from pathlib import Path
import struct

from emu_coupled import Coupled, SENTINEL
from emu_fine_seq import KIT, STRIDE, SEQ_PATTERN, PAT_LENGTH, SLOT_TRACK, TRACK_CUR, UI_TRACK
from emu_slides_paths import APP, CUR_A, key

TRACK = 1
FREQ = 67  # FLTR encoder E, common to sampler and native machines
RECORDER = 0x446478C8
LIVE_RECORDING = 0x40055DEC
VOICE_VALUES = 0x80003AF0


def observe_automation(build, stock, snapshot, output_dir):
    """Exercise the actual outbound audio-frame word during ordinary playback."""
    return _observe(build, stock, snapshot, output_dir, None, True)


def observe_machine_automation(build, stock, snapshot, output_dir, machine, replay=False):
    """Check the requested engine's panel writes while two sequencer steps record."""
    return _observe(build, stock, snapshot, output_dir, machine, replay)


def _observe(build, stock, snapshot, output_dir, name, replay):
    if not __debug__:
        raise RuntimeError("LIVE recording validation requires assertions enabled")
    c = Coupled(str(build), str(snapshot), str(stock), png_dir=str(output_dir), dsp=False)
    machine, panel = c.machine, c.panel
    held = [0] * 8

    def guest(address, *args):
        value, pc = c.call(address, *args)
        assert pc == SENTINEL, (hex(address), hex(pc))
        return value

    def periods(count):
        assert c.periods(count, ui=6000), c.halt

    def edge(code, down):
        group, bit = key(code)
        if down:
            held[group] |= 1 << bit
        else:
            held[group] &= ~(1 << bit)
        machine.pc = panel.panelin.buttons(machine.m, panel.profile, group, held[group])
        panel.settle(2_000_000)
        periods(2)

    def tap(code):
        edge(code, True)
        edge(code, False)

    def turn(delta):
        machine.pc = panel.panelin.encoder(machine.m, panel.profile, 4, delta)
        panel.settle(1_500_000)
        periods(2)

    pattern = c.long(SEQ_PATTERN)
    # Fixture timing only. All note and lock writes below use front-panel events.
    c.poke(pattern + PAT_LENGTH, struct.pack('>H', 4 if name is None else 2))
    table = pattern + 97872

    def cutoff_locks():
        memory = c.read(table, 80 * 258)
        for off in range(0, len(memory), 258):
            if memory[off:off + 2] == bytes((FREQ, TRACK)):
                return {s:v for s, (v,) in enumerate(struct.iter_unpack('>H', memory[off + 2:off + 258]))
                        if v != 0xffff}
        return {}

    def step():
        return c.read(TRACK_CUR + TRACK, 1)[0]

    def reach(target):
        for _ in range(900):
            if step() == target:
                return
            periods(1)
        raise AssertionError(f"Sequencer never reached step {target + 1}")

    recorder = c.long(RECORDER)
    model = guest(CUR_A, guest(APP))
    track = guest(0x4003B2EA, model, TRACK)
    flags = guest(c.long(c.long(track) + 40), track)
    target_steps = (0, 2 if name is None else 1)
    panel.settle(3_000_000)
    edge(16, True)
    tap(25 + TRACK)
    edge(16, False)
    assert c.read(UI_TRACK, 1)[0] == TRACK
    if name is not None:
        from emulib.live_record_machine import select_machine
        spec = Path(__file__).resolve().parents[2] / 'src/dnfw/mods/waverider_code.json'
        layout = json.loads(spec.read_bytes())['layout'] if c.sec3 != c.stock3 else {}
        select_machine(c, layout, TRACK, name)
    tap(3)
    tap(19)
    for target in target_steps:
        if not (machine.word(flags + target * 2) & 1):
            tap(25 + target)
        assert machine.word(flags + target * 2) & 1
    tap(19)

    sound_word = c.long(KIT) + 52 + STRIDE * TRACK + 20 + FREQ * 2
    initial = cutoff_locks()
    edge(19, True)
    edge(20, True)
    edge(20, False)
    edge(19, False)
    assert guest(LIVE_RECORDING, recorder) & 255, "REC + PLAY did not start LIVE RECORDING"
    recorded = {}
    direction = -1 if machine.word(sound_word) >= 16384 else 1
    for target, delta in zip(target_steps, (15 * direction, -27 * direction)):
        reach(target)
        for _ in range(3):
            turn(delta)
        value = machine.word(sound_word)
        actual = cutoff_locks()
        assert actual.get(target) == value, (target, value, actual)
        recorded[target] = value
        assert all(actual[s] == v for s, v in recorded.items()), (
            f"A later LIVE encoder turn changed an earlier cutoff lock. Captured {recorded}, stored {actual}")
    assert len(set(recorded.values())) == len(target_steps), recorded
    tap(21)
    assert not (guest(LIVE_RECORDING, recorder) & 255)
    after = cutoff_locks()
    assert after == {**initial, **recorded}, (initial, recorded, after)
    if not replay:
        assert not c.faults() and not c.halt, (name, c.faults()[:3], c.halt)
        return {'machine':name, 'passed':True, 'recorded':recorded}

    # Start ordinary playback with no further encoder input. Sample the track's
    # assigned voice and its word in the actual serialized ColdFire-to-DSP frame.
    tap(20)
    sent = {}
    for t in range(1500):
        periods(1)
        s = step()
        if s not in recorded or s in sent:
            continue
        for voice, owner in enumerate(struct.unpack('>16I', c.read(SLOT_TRACK, 64))):
            if owner != TRACK:
                continue
            src = machine.word(VOICE_VALUES + 2 * (17 + 101 * voice + FREQ))
            wire = struct.unpack_from('>H', c.last_frame, 218 + 146 * voice + 2 * (FREQ - 25))[0]
            if src == wire == recorded[s]:
                sent[s] = {'voice':voice, 'period':t, 'cutoff':wire}
                break
        if len(sent) == len(target_steps):
            break
    tap(21)
    assert set(sent) == set(recorded), (recorded, sent)
    assert cutoff_locks() == after, "Playback altered recorded cutoff values"
    assert not c.faults() and not c.halt, (c.faults()[:3], c.halt)
    return {'passed':True, 'recorded':recorded, 'outbound':sent}
