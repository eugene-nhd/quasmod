"""Install active-time accounting into a disposable copy of the RC7 scheduler."""
import argparse
import hashlib
from pathlib import Path


RC7_SCHEDULER = "422619f18d5c3406e84c1269418b88ac4b8770e381bcc918e9b8fa031921ad15"


# This class is inserted directly into sched.py. The bench can then run it as a
# single script, without changing its import environment or loading host files.
ACTIVE_CLOCK = '''
class SchedulerClock:
    """Only a long, unobserved interval can receive deadline credit."""
    MAX_UNOBSERVED = 120.0

    def __init__(self, notify, monotonic=time.monotonic, wall=time.time):
        self.notify = notify
        self.monotonic, self.wall = monotonic, wall
        self.last_tick, self.last_wall = monotonic(), wall()
        self.active = self.last_tick
        self.gaps = []

    def now(self):
        tick, wall = self.monotonic(), self.wall()
        gap = tick - self.last_tick
        wall_change = wall - self.last_wall - gap
        self.last_tick, self.last_wall = tick, wall
        # Linux monotonic time excludes normal guest suspend. Some VM pauses
        # also advance guest monotonic time. Charge at most two minutes for a
        # single interval that the normally two-second poll loop never saw.
        # Every subsequent poll continues the original deadline; a continuously
        # running but hung worker receives no grace. Keep the observed gap and
        # credit visible independently of the firmware verdict.
        charged = min(gap, self.MAX_UNOBSERVED)
        self.active += charged
        if gap > self.MAX_UNOBSERVED or abs(wall_change) > self.MAX_UNOBSERVED:
            row = {"unobserved_monotonic_s": round(gap, 1),
                   "wall_clock_change_s": round(wall_change, 1),
                   "active_s_charged": round(charged, 1)}
            self.gaps.append(row)
            self.notify(f"scheduler clock gap: {row}; worker deadlines use active time")
        return self.active
'''


def updated(original):
    if hashlib.sha256(original).hexdigest() != RC7_SCHEDULER:
        raise ValueError("Expected the RC7 scheduler after applying the release sched.patch")
    source = original.decode()
    before, body = source.split("class Sched:\n")
    # All elapsed/start/deadline arithmetic must use one clock, including
    # backfill predictions and stored cost measurements. stop() is a separate
    # bounded TERM/KILL wait and uses raw monotonic time.
    body = body.replace("time.time()", "self.clock.now()")
    body = body.replace("        self.t_start = self.clock.now()",
                        "        self.clock = SchedulerClock(self.say)\n"
                        "        self.t_start = self.clock.now()")
    body = body.replace("t = self.clock.now()\n            while self.clock.now() - t < wait:",
                        "t = time.monotonic()\n            while time.monotonic() - t < wait:")
    body = body.replace('        if self.dry:\n            limit /= self.dry',
                        '        if sid in ("matrix-fx-routing", "matrix-machines-menus", "matrix-mix-controls"):\n'
                        '            limit = max(10800.0, 3 * est + 900)\n'
                        '        if self.dry:\n            limit /= self.dry')
    body = body.replace('"steps": steps, "dry": bool(self.dry)',
                        '"clock": "scheduler-monotonic-active", "clock_gaps": self.clock.gaps,\n'
                        '               "steps": steps, "dry": bool(self.dry)')
    result = before + ACTIVE_CLOCK + "\n\nclass Sched:\n" + body
    compile(result, "sched.py", "exec")
    return result.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scheduler", type=Path)
    path = parser.parse_args().scheduler
    result = updated(path.read_bytes())
    path.write_bytes(result)


if __name__ == "__main__":
    main()
