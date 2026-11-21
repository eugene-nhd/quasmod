import numpy as np
from scipy import signal
import phaser_ref, dsl_phaser_test as T
def Hf(y, x, fs):
    s = int(0.15 * fs)
    f, pxy = signal.csd(x[s:, 0], y[s:, 0], fs=fs, nperseg=1024); _, pxx = signal.welch(x[s:, 0], fs=fs, nperseg=1024)
    return f, 20 * np.log10(np.abs(pxy / pxx) + 1e-9)
def notches(f, h):
    i = signal.argrelmin(h, order=3)[0]
    return [int(f[k]) for k in i if h[k] < -6 and 100 < f[k] < 18000]
rng = np.random.default_rng(5)
for p in ([64, 0, 0, 127, 64, 0, 0, 64], [30, 0, 0, 127, 64, 0, 0, 64], [100, 0, 0, 127, 64, 0, 0, 64]):
    x1 = np.clip(rng.standard_normal((int(0.6 * 44100) // 16 * 16, 2)) * 0.2, -.99, .99)
    y1 = phaser_ref.Phaser().run(x1, p)
    x2 = np.clip(rng.standard_normal((int(0.6 * 48000) // 16 * 16, 2)) * 0.2, -.99, .99)
    y2, _ = T.run(x2, p, 48000.0, len(x2) // 16)
    print(p, 'notches Hz 44.1k chip:', notches(*Hf(y1, x1, 44100)), ' 48k DSL:', notches(*Hf(y2, x2, 48000)))
