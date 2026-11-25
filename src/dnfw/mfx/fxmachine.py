"""v0.640, the FX machine (owner, 2026-11-24: "a new dedicated instrument called 'FX'. Which doesn't
output any sound, but tracks routed into it would utilize the effects that are assigned onto that
track (uses M icon). This FX channel would also utilize its own independent triggers").

- A machine type of its own (FX_TYPE), in MACHINE SEL's SYN column with the Monomachine machines and
  the Monomachine's M logo. Picking it sets the track's VOICES to 1 (v0.640: every machine does), a
  locked voice: the track always owns one voice, which is where its effect's output is mixed from.
- The DSP renders nothing for it: the lookup sends it to PERC's engine slot, whose voice code has no
  machine of that type (dnfw.perc.program), and the effects' loop zeroes its voices' lanes and mono
  blocks every block (dnfw.mfx2.program), so the track is silent of its own.
- What the track hears: the tracks routed to it (SETUP > TRACK > ROUTE AUDIO TO), summed with its
  own (silent) voice, through the effect in its FLTR slot, at its level, pan and sends. Its own trigs
  restart the effect's envelope and carry its p-locks, as any track's.
"""
FX_TYPE = 21
LONG_NAME, SHORT_NAME = "FX", "FX"
