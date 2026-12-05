"""Record an incoming MIDI note on the stock MIDI machine and inspect sequenced MIDI output."""
import struct
from pathlib import Path

from unicorn import UC_HOOK_CODE

from emu_coupled import Coupled, SENTINEL
from emu_fine_seq import KIT, PAT_LENGTH, SEQ_PATTERN, STRIDE, UI_TRACK
from emu_slides_paths import APP, CUR_A, PLAY, RECORD, STOP, key

TRACK = 3
NOTE = 64
VELOCITY = 95
MIDI_MACHINE = 4
MIDI_MESSAGE = 0x46A20800
INPUT_DISPATCH = 0x40207B90
OUTPUT_MESSAGE = 0x4012A7C6
LIVE_RECORDING = 0x40055DEC


def check_midi(build, stock, snapshot, output_dir):
    """Use the MIDI input task's message dispatch after its hardware RX queue.

    The emulator has no DIN UART9 or USB endpoint for sending MIDI over a cable.
    MIDI note on/off, sequencer storage and output queue processing run in firmware.
    """
    if not __debug__:
        raise RuntimeError("Live recording validation requires assertions enabled")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    c = Coupled(str(build), str(snapshot), str(stock), png_dir=str(output_dir), dsp=False)

    def call(address, *args):
        value, pc = c.call(address, *args)
        if pc != SENTINEL:
            raise RuntimeError(f"MIDI live recording stopped at {pc:#x} in {address:#x}")
        return value

    def periods(n):
        if not c.periods(n, ui=10000):
            raise RuntimeError(f"MIDI recording: emulation stopped: {c.halt}")

    masks = [0] * 8
    def edge(button, down):
        channel, bit = key(button)
        if down:
            masks[channel] |= 1 << bit
        else:
            masks[channel] &= ~(1 << bit)
        c.machine.pc = c.panel.panelin.buttons(c.machine.m, c.panel.profile, channel, masks[channel])
        c.panel.settle(1_500_000 if down else 2_000_000)
        periods(3)

    def tap(button):
        edge(button, True)
        edge(button, False)

    owner = call(APP)
    model = call(CUR_A, owner)
    track = call(0x4003B2EA, model, TRACK)
    flags = call(c.long(c.long(track) + 40), track)
    recorder = c.long(0x446478C8)
    def recorded_steps():
        return [i for i, (word,) in enumerate(struct.iter_unpack(">H", c.read(flags, 32))) if word & 1]

    # Only shorten the blank test loop and select the machine before recording.
    c.poke(c.long(SEQ_PATTERN) + PAT_LENGTH, struct.pack(">H", 4))
    edge(16, True)
    tap(25 + TRACK)
    edge(16, False)
    call(0x40031880, owner + 0xF4, TRACK, MIDI_MACHINE, 1, 1)
    assert c.read(UI_TRACK, 1)[0] == TRACK
    assert c.read(c.long(KIT) + 52 + STRIDE * TRACK + 0xDE, 1)[0] == MIDI_MACHINE
    assert recorded_steps() == []
    # A new MIDI machine's output defaults to OFF. Enable CHAN on its SRC page
    # using the front-panel FUNC + encoder A press, as a player must.
    tap(2)
    if call(0x4012A0D2, TRACK) == 0xFFFFFFFF:
        edge(17, True)
        tap(41)
        edge(17, False)
    out_channel = call(0x4012A0D2, TRACK)
    assert 0 <= out_channel < 16, "MIDI machine's output channel remained off"

    # Normal channel reception is on in the boot fixture; read the project's track assignment.
    channel = c.long(0x42431ABD + 4 * TRACK)
    assert 0 <= channel < 16 and channel != c.long(0x42431AB9)
    assert c.long(0x42431B35) and c.long(0x42431B11) & 1

    edge(RECORD, True)
    edge(PLAY, True)
    edge(PLAY, False)
    edge(RECORD, False)
    assert call(LIVE_RECORDING, recorder) & 255
    periods(140)
    def midi(status, velocity):
        c.poke(MIDI_MESSAGE, bytes((status | channel, NOTE, velocity)))
        call(c.long(INPUT_DISPATCH + (status >> 4) * 4), MIDI_MESSAGE, 3, 8)

    midi(0x90, VELOCITY)
    periods(30)
    midi(0x80, 0)
    periods(12)
    tap(STOP)
    steps = recorded_steps()
    assert len(steps) == 1 and steps[0] < 4, f"MIDI event wrote steps {steps}"
    assert not (call(LIVE_RECORDING, recorder) & 255)

    # Observe only egress after recording has stopped and the MIDI note was released.
    events = []
    def sent(uc, address, size, userdata):
        sp = uc.reg_read(c.K.UC_M68K_REG_A7)
        if c.long(sp + 4) == 3:
            payload = c.read(c.long(sp + 8), 3)
            if payload[0] & 0xF0 in (0x80, 0x90):
                events.append(list(payload))

    hook = c.uc.hook_add(UC_HOOK_CODE, sent, begin=OUTPUT_MESSAGE, end=OUTPUT_MESSAGE)
    # The first played note already translated the output routine. Recompile
    # those blocks so Unicorn inserts this new observer on the replayed note.
    c.machine.flush()
    try:
        tap(PLAY)
        periods(310)
    finally:
        c.uc.hook_del(hook)
    # Require a complete note during playback itself. STOP's all-notes-off
    # handling cannot satisfy the release half of this check.
    expected_on = [0x90 | out_channel, NOTE, VELOCITY]
    note_messages = [msg for msg in events if msg[1] == NOTE and (msg[0] & 15) == out_channel]
    assert note_messages and note_messages[0] == expected_on, (expected_on, note_messages)
    assert any(msg[0] & 0xF0 == 0x80 or msg[2] == 0 for msg in note_messages[1:]), note_messages
    tap(STOP)
    assert recorded_steps() == steps
    assert c.halt is None and not c.faults(), (c.halt, c.faults())
    return dict(passed=True, machine="MIDI", type=MIDI_MACHINE, recorded_steps=steps,
                note=NOTE, velocity=VELOCITY, input_channel=channel + 1,
                output_channel=out_channel + 1, midi_messages=note_messages,
                boundary="MIDI input task dispatch to outgoing MIDI message bytes before the hardware interfaces")
