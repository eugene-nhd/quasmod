"""stereo lane (2026-12-19): FUNC + SAMP's knob pushed (D) on a sample machine's SRC page sets the track's STEREO / MONO
(machines.ST_REC), with the real keys through the stock key path. Checks: it flips the sound's value both ways; FUNC
alone or D pushed alone changes nothing; on another page (FLTR) and on a non-sample machine it is not ours: the value
stays; a track that becomes a sample machine starts STEREO."""
import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from emu_v0647_locks import prepare
from emu_slides_paths import Paths
from dnfw.sampler import machines as SM

FUNC, SRC, FLTR, NO = 17, 2, 3, 12
D_PUSH = 41 + 3


def key(code):
    return divmod(code - 1, 8)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "main", "layout", "snapshot", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    lay = json.loads(a.layout.read_text())
    lay = lay.get("layout", lay)
    m, panel = prepare(SimpleNamespace(stock=a.stock, main=a.main, snapshot=a.snapshot, png_dir=a.out))
    ui = Paths(m, panel, lay, lambda *unused: None, {})
    owner = ui.call(0x4018A97A)
    sound = m.long(0x800052A0) + 52
    st = lambda: m.word(sound + 20 + 2 * SM.ST_SLOT)          # noqa: E731
    put = lambda v: m.write(sound + 20 + 2 * SM.ST_SLOT, v.to_bytes(2, "big"))   # noqa: E731

    def tap(code, after=3_000_000):
        panel.tap(key(code), after=after)

    def func_d():
        m.pc = panel.panelin.press(m.m, panel.profile, *key(FUNC))
        panel.settle(1_000_000)
        tap(D_PUSH, after=2_000_000)
        m.pc = panel.panelin.release(m.m, panel.profile, *key(FUNC))
        panel.settle(3_000_000)

    def commit(name):
        tap(FLTR)
        ui.call(lay["smp_machine_commit"], owner + 0xf4, 0, SM.TYPE_OF[name], 1, 1)

    checks, trace = {}, []
    put(0)
    commit("ONESHOT")
    checks["a track made a sample machine starts STEREO"] = st() == SM.ST_ON_VALUE
    trace.append(["after commit", st()])
    tap(SRC)
    panel.screen("src-before")
    clock = 0x4058E8D4                                         # frames, 1,500 a second; still in this snapshot,
    now = [5000]                                               # and the page redraws on its ticks: moved here

    def run_for(frames):
        for _ in range(frames // 25):
            now[0] += 25
            m.write(clock, now[0].to_bytes(4, "big"))
            panel.settle(300_000)

    m.write(clock, now[0].to_bytes(4, "big"))
    func_d()
    run_for(300)                                               # a fifth of a second
    panel.screen("src-mono-message")
    shown = bytes(panel.capture.frames[-1])
    checks["FUNC + D on SRC sets MONO"] = st() == SM.ST_MONO_VALUE
    trace.append(["FUNC+D", st()])
    run_for(1800)                                              # past the second
    panel.screen("src-mono")
    gone = bytes(panel.capture.frames[-1])
    checks["the MONO box shows, then goes after a second"] = shown != gone
    func_d()
    checks["FUNC + D again sets STEREO"] = st() == SM.ST_ON_VALUE
    before = st()
    tap(D_PUSH)
    checks["D pushed alone changes nothing"] = st() == before
    tap(NO)
    tap(FUNC)
    checks["FUNC alone changes nothing"] = st() == before
    tap(FLTR)
    func_d()
    checks["FUNC + D on FLTR is not ours"] = st() == before
    tap(SRC)
    tap(SRC)                                                   # SRC's page 2
    func_d()
    checks["FUNC + D on SRC page 2 sets MONO"] = st() == SM.ST_MONO_VALUE
    panel.screen("src2-mono")
    func_d()
    tap(FLTR)
    ui.call(lay["smp_machine_commit"], owner + 0xf4, 0, 0, 1, 1)   # a non-sample machine (FM)
    put(SM.ST_ON_VALUE)
    tap(SRC)
    func_d()
    checks["FUNC + D on a non-sample machine is not ours"] = st() == SM.ST_ON_VALUE
    # the MONO tag in the title bar: a stereo sample in slot 1 (its directory entry as the loader writes it), SAMP 1
    tap(FLTR)
    ui.call(lay["smp_machine_commit"], owner + 0xf4, 0, SM.TYPE_OF["ONESHOT"], 1, 1)
    entry = SM.MIRROR + 8
    m.write(entry, (0x84000000 + SM.DATA_OFFSET).to_bytes(4, "little") + (48000).to_bytes(4, "little"))
    m.write(entry + 12, bytes([2]))
    m.write(lay["smp_dir_ok"], (1).to_bytes(4, "big"))
    m.write(sound + 20 + 2 * SM.RECORDS[SM.SAMP_REC][0], (1 << 8).to_bytes(2, "big"))
    put(SM.ST_ON_VALUE)
    tap(SRC)
    run_for(300)
    tags0 = m.long(lay["smp_st_tags"])
    panel.screen("tag-stereo")
    func_d()
    run_for(1800)                                              # the box gone, the tag stays
    panel.screen("tag-mono")
    tags1 = m.long(lay["smp_st_tags"])
    func_d()
    run_for(1800)
    tags2 = m.long(lay["smp_st_tags"])
    run_for(300)
    tags3 = m.long(lay["smp_st_tags"])
    panel.screen("tag-stereo-again")
    trace.append(["tags", tags0, tags1, tags2, tags3])
    checks["M / S tag: drawn for a stereo sample, both settings"] = (
        st() == SM.ST_ON_VALUE and tags0 > 0 and tags1 > tags0 and tags3 > tags2)
    checks["no faults"] = not m.m.faults
    ok = all(checks.values())
    (a.out / "stereo-toggle.json").write_text(json.dumps(dict(
        passed=ok, main_sha256=hashlib.sha256(a.main.read_bytes()).hexdigest(), checks=checks, trace=trace), indent=2))
    print("PASS" if ok else "FAIL", [k for k, v in checks.items() if not v], flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
