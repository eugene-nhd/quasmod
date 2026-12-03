"""Select and calibrate the existing scientific Python for RC7's coupled DTIM check."""


def patch_gate(source: str) -> str:
    """Apply only to the released gate layout, before or after registering matrix suites."""
    changes = (
        (
            '("dtimplay", "live-record", "slice-length-panel", "dtim-control-audio")',
            '("dtimplay", "live-record", "slice-length-panel")',
        ),
        (
            '''        control_audio_cmd = [*emulator, "-u", "scripts/verify_dtim_control_audio.py",''',
            '''        control_calibration = work / "dtim-control-emac"
        control_emulator = ["bash", wrapper, "--results", control_calibration, ui_python]
        control_audio_cmd = [*control_emulator, "-u", "scripts/verify_dtim_control_audio.py",''',
        ),
        (
            '''        control_audio_env = {**live_env, **wet_env}

        def control_audio_body(tdir):
''',
            '''        # The scientific interpreter supplies NumPy. The existing UI environment
        # supplies the bench's patched ColdFire bindings to the same interpreter.
        control_audio_env = {**ui_env, **wet_env}
        control_calibration_key = []
        control_error = None
        if wanted("dtim-control-audio"):
            probe = "import sys, numpy, unicorn; print(sys.version, numpy.__version__, unicorn.__version__)"
            rc, detail = run("DTIM audio Python and EMAC calibration", [*control_emulator, "-c", probe],
                             logs, env=control_audio_env)
            if rc:
                control_error = "DTIM audio interpreter/calibration failed: " + detail[-1400:]
                control_calibration_key = ["failed", control_error]
            else:
                inputs = [ROOT / wrapper, HERE / "emulib/emac_vectors.py", HERE / "emulib/coldfire_emac.c"]
                inputs.extend(sorted(control_calibration.iterdir()))
                control_calibration_key = [detail.strip(), *[
                    f"{p.name}={hashlib.sha256(p.read_bytes()).hexdigest()}" for p in inputs]]

        def control_audio_body(tdir):
            if control_error is not None:
                return False, control_error
''',
        ),
        (
            '[control_audio_cmd, [sha], sorted(control_audio_env.items()), calibration_key], control_audio_body)',
            '[control_audio_cmd, [sha], sorted(control_audio_env.items()), control_calibration_key], control_audio_body)',
        ),
    )
    for original, updated in changes:
        if source.count(original) != 1:
            raise ValueError("Unexpected RC7 DTIM control-audio gate layout")
        source = source.replace(original, updated)
    return source
