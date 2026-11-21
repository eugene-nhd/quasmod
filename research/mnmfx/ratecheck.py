"""The rate check: an effect's transfer function in Hz at the MnM's 44.1 kHz (the chip model) and at
48 kHz (the port), static modulation (SPD 0), white noise in; H = Pyx / Pxx (Welch)."""
import sys, numpy as np
from scipy import signal
import chorus_ref, flanger_ref, phaser_ref, port_chorus, port_flanger

def H(fx, fs, secs=1.0, seed=3, ch=0):
    rng = np.random.default_rng(seed)
    n = int(fs * secs) // 16 * 16
    x = np.clip(rng.standard_normal((n, 2)) * 0.2, -0.99, 0.99)
    y = fx(x)
    s = int(0.3 * fs)
    f, pxy = signal.csd(x[s:, ch], y[s:, ch], fs=fs, nperseg=2048)
    _, pxx = signal.welch(x[s:, ch], fs=fs, nperseg=2048)
    return f, 20 * np.log10(np.abs(pxy / pxx) + 1e-12)

def compare(name, chipfx, portfx, bands=(200, 15000)):
    f1, h1 = H(chipfx, 44100.0); f2, h2 = H(portfx, 48000.0)
    h2i = np.interp(f1, f2, h2)
    m = (f1 >= bands[0]) & (f1 <= bands[1])
    d = np.abs(h1[m] - h2i[m])
    print(f"{name}: |dH| median {np.median(d):.2f} dB, 90% {np.percentile(d, 90):.2f} dB, max {d.max():.2f} dB")

if __name__ == '__main__':
    for p in ([64, 64, 0, 127, 64, 0, 0, 64], [20, 100, 0, 127, 120, 0, 0, 64], [100, 30, 0, 64, 10, 64, 0, 64]):
        compare(f"FLANGER {p}", lambda x: flanger_ref.Flanger().run(x, p),
                lambda x: port_flanger.PortFlanger(rate=48000.0, chip=True).run(x, p))
        compare(f"CHORUS {p}", lambda x: chorus_ref.Chorus().run(x, p),
                lambda x: port_chorus.PortChorus(rate=48000.0, chip=True).run(x, p))
