"""tools/patcher/dn2patch.py, the in-browser patcher's Python (dn2mk2's patcher.html).

What it adds to the build is reading the owner's files as Elektron ship them: the
Machinedrum's .syx rebuilt into its flash image, the DT2's section 7 taken from its .syx,
and either inside a .zip."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import pathlib
import shutil
import subprocess
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MD = ROOT.parent / "md163"


def _mod():
    spec = importlib.util.spec_from_file_location("dn2patch", ROOT / "tools" / "patcher" / "dn2patch.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_md_image_from_the_syx_carries_the_flash_image_chain():
    syx, bin_ = MD / "md_uw_os1.63.syx", MD / "md_uw_os1.63.bin"
    if not (syx.is_file() and bin_.is_file()):
        pytest.skip("the Machinedrum's OS files are not beside the repository")
    img, ref = _mod().md_image(syx.read_bytes()), bin_.read_bytes()
    assert len(img) == len(ref) == 8 << 20
    # every byte the syx carries is the flash image's, and it carries the chain whole
    carried = [i for i in range(0x4000, len(img), 64) if img[i:i + 64] != b"\xff" * 64]
    assert all(img[i:i + 64] == ref[i:i + 64] for i in carried)
    end = 0x4000
    import struct
    for _ in range(3):
        clen, _ck = struct.unpack_from(">II", ref, end)
        end += 8 + clen
    assert img[0x4000:end] == ref[0x4000:end]
    assert img[0xC5458:0xC545B] == b"163"


def test_unzip_takes_the_one_file_or_refuses():
    m = _mod()
    raw = b"\xf0 not a zip \xf7"
    assert m.unzip(raw, (".syx",)) == raw
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.txt", "x")
        z.writestr("os.syx", raw)
    assert m.unzip(buf.getvalue(), (".syx",)) == raw
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w") as z:
        z.writestr("a.syx", raw)
        z.writestr("b.syx", raw)
    with pytest.raises(m.PatchError):
        m.unzip(buf2.getvalue(), (".syx",))


def test_md_image_refuses_other_files():
    m = _mod()
    with pytest.raises(m.PatchError):
        m.md_image(b"\xf0\x00\x20\x3c\x02\x00\x7e\xf7" * 10)


def test_dt2_section7_checks_its_sha():
    m = _mod()
    assert m.DT2_SEC7_SHA == __import__("dnfw.dt2.rom", fromlist=["SHA256"]).SHA256


def test_the_page_saves_only_the_cleared_sha():
    page = (ROOT / "tools" / "web" / "patcher.html").read_text()
    assert "got === b.sha256" in page and "$(\"#save\").disabled = false" in page
    worker = (ROOT / "tools" / "web" / "patcher-worker.js").read_text()
    assert "zipSha" in worker and "pyodide/v0.27.7" in worker


def test_web_bundle_names_as_the_worker_reads_them():
    """2026-11-15 (NiKo, v0.54-t1: "the mod's version file cannot be read"): dn2mk2's
    patcher-worker.js wrote VERSION only for X.Y names; web_bundle now refuses a bundle whose
    name the worker's pattern would not read back as its version"""
    import importlib.util
    import pathlib
    spec = importlib.util.spec_from_file_location(
        "web_bundle", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "web_bundle.py")
    W = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(W)
    worker = (ROOT / "tools" / "web" / "patcher-worker.js").read_text()
    assert f"zipUrl.match(/{W.WORKER_NAME.pattern}/)" in worker
    assert W.worker_version("dnfw-v0.55.zip") == "0.55"
    assert W.worker_version("dnfw-v0.54-t1.zip") == "0.54-t1"
    assert W.worker_version("dnfw-v0.30.1.zip") is None      # (before VERSION: none written)


def test_promote_only_the_published_byte_identical_candidate(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("web_bundle", ROOT / "scripts" / "web_bundle.py")
    packager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    zip_name = "dnfw-v0.55-t2.zip"
    bundle = b"published patch code"
    (tmp_path / zip_name).write_bytes(bundle)
    want = hashlib.sha256(b"cleared firmware").hexdigest()
    candidate = dict(version="0.55-t2", name="FX-RC", sha256=want, zip=zip_name,
                     zip_sha256=hashlib.sha256(bundle).hexdigest(), test=True, inputs=["dn2"])
    older = {"version": "0.54", "name": "FX"}
    manifest = tmp_path / "builds.json"
    initial = json.dumps([candidate, older])
    manifest.write_text(initial)
    with pytest.raises(ValueError, match="candidate's X.Y"):
        packager.promote(tmp_path, "0.56", "FX", "0.55-t2", want)
    with pytest.raises(ValueError, match="cleared candidate"):
        packager.promote(tmp_path, "0.55", "FX", "0.55-t2", "different")
    monkeypatch.setattr(packager, "isolated_rebuild", lambda data, version: "wrong image")
    with pytest.raises(ValueError, match="does not reproduce"):
        packager.promote(tmp_path, "0.55", "FX", "0.55-t2", want)
    assert manifest.read_text() == initial

    def rebuild(data, version):
        assert data == bundle and version == "0.55-t2"
        return want

    monkeypatch.setattr(packager, "isolated_rebuild", rebuild)
    packager.promote(tmp_path, "0.55", "FX", "0.55-t2", want)
    stable, previous = json.loads(manifest.read_text())
    assert stable == {**{k: v for k, v in candidate.items() if k != "test"}, "version": "0.55",
                      "name": "FX", "file": "DN2mod_v0.55_FX_OS1.11.syx"}
    assert previous == older
    promoted = manifest.read_bytes()
    packager.promote(tmp_path, "0.55", "FX", "0.55-t2", want)
    assert manifest.read_bytes() == promoted
    (tmp_path / zip_name).write_bytes(b"changed bundle")
    with pytest.raises(ValueError, match="differs from the manifest"):
        packager.promote(tmp_path, "0.55", "FX", "0.55-t2", want)


def test_version_picker_keeps_candidates_separate():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is needed to exercise the patcher UI")
    page = (ROOT / "tools" / "web" / "patcher.html").read_text()
    picker = page[page.index("function showVersions("):page.index('fetch("patcher/builds.json"')]
    script = """
const assert = require("node:assert/strict");
const list = [{version: "rc7", test: true}, {version: "stable"}];
list.forEach(b => Object.assign(b, {name: b.version, sha256: b.version}));
const groups = [];
const select = {replaceChildren: () => groups.splice(0), append: g => groups.push(g)};
const controls = {"#ver": select};
const $ = id => controls[id] ||= {};
const document = {createElement: () => ({options: [], append(o) {this.options.push(o)}})};
class Option {constructor(text, value) {Object.assign(this, {text, value})}}
const label = b => b.version, cur = () => list.find(b => b.version === select.value);
let failed, out;
function ready() {}
""" + picker + """
showVersions(list);
assert.deepEqual(groups.map(g => g.label), ["Stable releases", "Test builds"]);
assert.deepEqual(groups.map(g => g.options[0].value), ["stable", "rc7"]);
assert.match(groups[0].options[0].text, /latest/);
assert.match(groups[1].options[0].text, /TEST/);
assert.doesNotMatch(groups[1].options[0].text, /latest/);
for (const version of ["stable", "rc7", "stable"]) {
  select.value = version;
  showVersion();
  assert.equal($("#testWarning").hidden, version !== "rc7");
  assert.equal($("#save").disabled, true);
}
"""
    subprocess.run([node, "-e", script], check=True)
