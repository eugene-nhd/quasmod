"""Recorder staging keeps the original float order and every persistent byte.

The frozen staging block is source-derived from the pre-optimization recorder.
Only the staging interval is substituted; command handling, PCM conversion and
SPI report generation still execute through the complete production recorder.
DSL arithmetic is float32: this test makes no 40-bit hardware claim.
"""
import inspect
import random

from dnfw.perc.dsl import Mem, Prog, bits
from dnfw.perc import program as PP
from dnfw.sampler import program as P, live as SL, machines as SM

# Before-change recorder function SHA256: 907674f03ffb32988176cfcc82c1ff8504a6761f9f51f44b02ef4ada53347097
LEGACY_STAGING = r'''
    p.iconst(6, 0)
    p.st(C["x"], 6)

    def frame():
        p.ld(6, C["x"])
        p.lsh(7, 6, 2)
        p.ld(9, C["a"])
        p.ipass(12, 9)
        p.iop(9, 12, "+", 7)
        p.seti(1, 9)
        p.ldi(3, 0, 1)                        # L
        p.ldi(4, 32, 1)                       # R
        p.ld(8, C["rchan"])
        p.iconst(12, 1)
        p.if_(8, "EQ", 12, lambda: p.fpass(4, 3), kind="i")
        p.iconst(12, 2)
        p.if_(8, "EQ", 12, lambda: p.fpass(3, 4), kind="i")
        p.fop(3, 3, "+", 4)
        p.fconst(12, 0.5)
        p.fop(3, 3, "*", 12)                  # mono
        p.ld(8, C["rsrc"])
        p.iconst(12, 2)
        p.if_(8, "GE", 12, lambda: (p.fconst(12, 1.0 / SM.TRK_GAIN), p.fop(3, 3, "*", 12)),
              kind="i")                       # a track's slot carries it x TRK_GAIN

        p.fconst(12, 0.999969)
        p.fop(3, 3, "MIN", 12)
        p.fconst(12, -1.0)
        p.fop(3, 3, "MAX", 12)
        p.ld(5, C["rpk"])                     # the block's peak
        p.fconst(12, 0.0)
        p.fop(6, 12, "-", 3)
        p.fop(6, 6, "MAX", 3)
        p.fop(5, 5, "MAX", 6)
        p.st(C["rpk"], 5)
        p.ld(6, C["x"])
        p.lsh(7, 6, 2)
        p.iconst(12, SM.REC_STAGE)
        p.iop(7, 12, "+", 7)
        p.seti(1, 7)
        p.sti(0, 1, 3)                        # staged as floats
        p.iconst(12, 1)
        p.iop(6, 12, "+", 6)
        p.st(C["x"], 6)
    p.loop(C["n"], 32, frame)

'''


def legacy_recorder():
    source = inspect.getsource(P.recorder)
    marker = '    p.st(C["a"], 9)\n'
    start = source.index(marker, source.index("# the source's block, mono")) + len(marker)
    end = source.index('    p.ld(1, C["rst"])\n', start)
    scope = dict(P.recorder.__globals__)
    exec(compile(source[:start] + LEGACY_STAGING + source[end:],
                 '<frozen-recorder-staging>', 'exec'), scope)
    return scope['recorder']


def test_recorder_staging_audio_pcm_and_reports_remain_exact():
    layout = SL.layout()
    cells = layout.C
    old = legacy_recorder()
    rng = random.Random(648812)
    savings = []
    for source in range(18):
        for channel in range(3):
            for state in range(4):
                for signal in ('zero', 'edges', 'noise'):
                    initial = {address: 0 for address in cells.values()}
                    initial.update({address: 0 for address in P.LK.values()})
                    initial.update({cells['rsrc']: source, cells['rchan']: channel,
                        cells['rst']: state, cells['rseq']: 17,
                        layout.pool + SM.CMD_OFFSET: 17,
                        cells['rmax']: 64, cells['rbase']: layout.pool + SM.REC_OFFSET,
                        cells['rent']: layout.pool + 8, cells['rmode']: rng.randrange(12),
                        cells['rthr']: bits(0.1), PP.TRIG_WORD: 0x80010000})
                    address = (SM.IN_BUF if source == 0 else SM.MAIN_TAP if source == 1
                               else SM.TRK_BUF + 256 * (source - 2))
                    edges = (-4., -1., -0., 0., .00001, .5, .999969, 1., 4.)
                    for index in range(64):
                        value = (0.0 if signal == 'zero' else edges[index % len(edges)]
                                 if signal == 'edges' else rng.uniform(-4, 4))
                        initial[address + 4 * index] = bits(value * SM.TRK_GAIN if source >= 2 else value)
                    results = []
                    for function in (old, P.recorder):
                        memory = Mem(initial.get)
                        program = Prog('run', mem=memory)
                        function(program, layout)
                        results.append((memory, program.steps))
                    before, after = results
                    addresses = set(before[0].w) | set(after[0].w) | set(initial)
                    assert all(before[0].get(at) == after[0].get(at) for at in addresses), (
                        source, channel, state, signal)
                    savings.append(before[1] - after[1])
    assert len(savings) == 648
    assert min(savings) >= 875


def test_only_established_linear_dags_are_postmodified():
    program = Prog('emit')
    P.recorder(program, SL.layout())
    emitted = program.text()
    # Native L3/L5 may be nonzero; the entry/tail save index values, not lengths.
    # All recorder postmodifies must retain the established I1/I2/I4 convention.
    import re
    assert set(map(int, re.findall(r'DM\(I(\d+), M6\)', emitted))) <= {1, 2, 4}
    # Peak must return to memory for each sample, preserving its rounding boundary.
    stage = inspect.getsource(P.recorder).split("# the source's block, mono", 1)[1]
    stage = stage.split('    p.ld(1, C["rst"])', 1)[0]
    assert 'p.ld(5, C["rpk"])' in stage and 'p.st(C["rpk"], 5)' in stage
