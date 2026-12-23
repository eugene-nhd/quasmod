"""(VA4 fork) Copied from synth-model src/vasynth/__init__.py at synth-model commit bb016a4 (the va lane's prototype), for VA4's
DSP program (dnfw.va.program with VA4): VA4's additions are made here, never in synth-model. Original docstring follows.

vasynth: a reference model of a VA subtractive voice, rendered offline to WAV.

Follows the dn2mk2 pipeline: this float64 model is the sound, chosen by ear,
before any DSP port. 48 kHz, 32-sample blocks, like the Digitone II.
"""
RATE = 48000
BLOCK = 32
