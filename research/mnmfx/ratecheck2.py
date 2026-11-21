"""Rate check by impulse: the taps' times (ms) at 44.1k (chip model) and 48k (port), no feedback,
static LFO; the chip models are fed after their start-up fades."""
import numpy as np, chorus_ref, flanger_ref, port_chorus, port_flanger
def ir(fx_cls, kw, fs, p, warm=300):
    fx = fx_cls(**kw); n = 16 * (warm + 200)
    x = np.zeros((n, 2)); x[warm * 16, :] = 0.5
    y = fx.run(x, p)[warm * 16:]
    return y[:, 0] / 0.5
def peaks(h, fs, k):
    idx = np.argsort(-np.abs(h))[:k * 3]
    t = sorted(set(int(i) for i in idx))
    # cluster neighbouring samples (interpolated taps) into one, weighted
    out, cur = [], [t[0]]
    for i in t[1:]:
        if i - cur[-1] <= 2: cur.append(i)
        else: out.append(cur); cur = [i]
    out.append(cur)
    ms = sorted([1000 * np.sum([i * abs(h[i]) for i in c]) / np.sum([abs(h[i]) for i in c]) / fs for c in out], key=lambda m: m)
    return [round(m, 3) for m in ms[:k + 1]]
for p in ([64, 64, 0, 127, 64, 0, 0, 64], [20, 100, 0, 127, 64, 0, 0, 64], [127, 30, 0, 127, 64, 0, 0, 64]):
    print('CHORUS', p, peaks(ir(chorus_ref.Chorus, {}, 44100, p), 44100, 3), peaks(ir(port_chorus.PortChorus, dict(rate=48000.0), 48000, p), 48000, 3))
    print('FLANGER', p, peaks(ir(flanger_ref.Flanger, {}, 44100, p), 44100, 2), peaks(ir(port_flanger.PortFlanger, dict(rate=48000.0), 48000, p), 48000, 2))
