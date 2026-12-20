"""Resource limits for independent gate subprocesses. Never changes a step's verdict."""
import os

# Explicit selection. These scripts use distinct reports, logs and trace directories.
# EMAC consumers are given individual compilation directories by ship_gate.
# Start the longer tests early, filling holes around multi-process jobs.
ORDER = (
    "machines", "live-record", "plock-detents", "stroute", "boot", "slicekeys",
    "t8-fx-stress", "gnd-overload", "swave-overload", "fxload-xreverb", "fxload-chain",
    "fxload-sampler", "fxload-route", "fxload-xmix", "fxload-mdly", "fxload-dynamix",
    "fxload-longchain", "fxload-xmdly", "fxload-xdynamix", "slicemode", "samplerdisplay",
    "drive", "sample-picker", "fuzz", "fineknob", "trigsamp", "slides", "seqload",
    "jump", "erase", "t8-encoders", "sample-ui", "digitakt-src-turns", "sttoggle", "delayctrl",
    "samp-live-lock", "dtimplay", "slice-length-panel", "slicefine", "slice", "stload",
    "lpq", "drivenav", "pools", "link16", "alloc", "samplist", "dsp-upload", "depack",
    "dtim-github", "link16-dead",
)
JOBS = {"machines": ("DNFW_MACHINES_JOBS", 0), "live-record": ("DNFW_LIVE_RECORD_JOBS", 1),
        "samp-live-lock": ("DNFW_LIVE_RECORD_JOBS", 1), "plock-detents": ("DNFW_PLOCK_DETENT_JOBS", 4),
        "dtim-github": ("DNFW_DTIM_JOBS", 3)}
FIXED = {"slicemode": 3, "dtimplay": 2, "drive": 2, "stroute": 3}

def cost(sid, dsp, env):
    if sid in JOBS:
        key, default = JOBS[sid]
        workers = int(env.get(key, default))
        if workers < 1:  # A script choosing its own number of workers stays exclusive.
            return (10**6, 10**6)
    else:
        workers = FIXED.get(sid, 1)
    return workers, workers * (2.5 if sid in dsp or sid == "stroute" else 1.5)

def capacity(cpus, available, requested):
    # The separate serial lane and OS keep a core and 3 GB. Cap small-memory
    # hosts by the more expensive worker type before permitting concurrency.
    gb = max(0., available - 3.)
    return (max(1, min(cpus - 1, requested, int(gb // 1.5))) if gb >= 5 else 1, gb)

def plan(todo, dsp, slots, gb, env=os.environ):
    weights = {}
    if slots >= 2:
        for sid in todo:
            if sid in dsp or sid in ORDER:
                cpu, mem = cost(sid, dsp, env)
                if cpu <= slots and mem <= gb:
                    weights[sid] = (cpu, mem)
    queue = [sid for sid in ORDER if sid in weights]
    queue.extend(sid for sid in weights if sid not in ORDER)
    assert len(queue) == len(weights) == len(set(queue))
    return list(weights), queue, weights

def fitting(queue, weights, cpu, gb):
    """A large task waiting for cores must not leave smaller gaps idle."""
    for idx, sid in enumerate(queue):
        cores, memory = weights[sid]
        if cores <= cpu and memory <= gb:
            return idx
    return None

def unit_files(tests, routed, route_passed):
    # One process, one image, one run. Never infer success from old receipts.
    return [p for p in tests if not route_passed or p not in routed]
