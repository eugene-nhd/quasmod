import sys, numpy as np
sys.path.insert(0,'/home/claude/work/mnmre/model'); import harness
from chorus_ref import Chorus
def emu(p, x, blocks):
    inp = x[:blocks*16].reshape(blocks, 32)
    P=[0,0,127,127,64,64,64,0, 0,127,0,0,0,32,64,64, 64,64,0,64,64,28,0,127]
    r = harness.run([dict(name='c', id=15, blocks=blocks, evs=[(0,1,(60<<11)//12,p,P)], inp=inp)],
                    render_only=True, fxin=True)['c']['r']
    return r.reshape(-1, 2)
def test(p, blocks=700, seed=1):
    t = np.arange(blocks*16)/44100.
    rng=np.random.default_rng(seed)
    x = np.stack([0.4*np.sin(2*np.pi*440*t)+0.1*rng.standard_normal(len(t)), 0.4*np.sin(2*np.pi*663*t)], 1)
    x = np.clip(x, -0.99, 0.99)
    e = emu(p, x, blocks)
    m = Chorus().run(x, p)
    s = slice(150*16, None)
    err = e[s]-m[s]
    snr = 10*np.log10(np.sum(e[s]**2)/max(np.sum(err**2),1e-30))
    print(p, 'rms emu %.4f model %.4f  SNR %.1f dB  maxerr %.2e' % (np.sqrt(np.mean(e[s]**2)), np.sqrt(np.mean(m[s]**2)), snr, np.abs(err).max()))
    return e, m
if __name__ == '__main__':
    for p in ([64,64,64,127,0,0,127,64],[64,64,64,64,64,64,64,64],[100,127,90,127,127,127,0,100],[10,30,127,100,120,30,40,64],[127,127,20,127,127,127,127,127]):
        test(p)
