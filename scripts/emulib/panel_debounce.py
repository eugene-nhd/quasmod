"""Check OS 1.11's panel driver at its real 4096-tick rollover."""

import struct


def verify_rollover(machine, call):
    clock = 0x466758B0
    timestamps = 0x445A0D9C
    counters = 0x445A0DC4
    receive_byte = 0x4011FCDC
    timer_tick = 0x4011F5DC
    checks = {}

    def require(name, observed, expected):
        if observed != expected:
            raise AssertionError(f"{name}: expected {expected}, got {observed}")
        checks[name] = observed

    def set_clock(tick):
        machine.write(clock, struct.pack(">I", tick))

    def send(header, data):
        # Use the stock UART parser at an exact guest tick. The full browser
        # sequence separately exercises DMA delivery, interrupts and polling.
        call(receive_byte, header)
        call(receive_byte, data)

    def counter_step(name, channel, delta, expected):
        address = counters + 4 * channel
        before = machine.long(address)
        send(0x30 + channel, delta & 255)
        require(name, machine.long(address) - before, expected)

    def read_stamps():
        return list(struct.unpack(">9i", machine.read(timestamps, 36)))

    set_clock(4090)
    send(0x25, 1)  # push and release encoder A in the stock panel decoder
    send(0x25, 0)
    require("actual A release stamped", read_stamps()[0], 4090)
    # B through level span an old epoch, the debounce boundary, and a
    # release at tick 4096 just before the panel task publishes tick zero.
    machine.write(timestamps + 4, struct.pack(">8i", 0, 1, 4055, 4056, 4057, 4080, 4095, 4096))
    set_clock(4095)
    counter_step("release still suppresses at tick 4095", 0, 1, 0)
    counter_step("old release accepts before wrap", 1, -1, 1)
    call(timer_tick)
    require("stock clock rolled", machine.long(clock), 0)
    require("all nine release ages rebased", read_stamps(), [-6, -40, -40, -40, -40, -39, -16, -1, 0])
    counter_step("old release accepts at tick zero", 1, 1, 1)
    counter_step("recent release suppresses at tick zero", 0, 1, 0)
    set_clock(33)
    counter_step("recent release suppresses through elapsed tick 39", 0, -1, 0)
    set_clock(34)
    counter_step("recent release accepts on elapsed tick 40", 0, -1, 1)

    for epoch in range(2, 4):
        set_clock(4095)
        call(timer_tick)
        require(f"epoch {epoch} keeps expired releases expired", read_stamps(), [-40] * 9)
        counter_step(f"epoch {epoch} accepts immediately", 0, 1, 1)
    return checks
