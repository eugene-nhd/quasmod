"""Prepare the two images' MAIN OS and DSP sections for a single validator run."""

from __future__ import annotations

import argparse
import hashlib
import pathlib

from dnfw.cli.files import read_image
from dnfw.firmware.load import load


NAMES = ("stock-main.bin", "stock-dsp.bin", "build-main.bin", "build-dsp.bin")


def unpack(firmware):
    return tuple(firmware.container.find(i).unpack() for i in (3, 7))


def fingerprint(stock_bytes, build_bytes, sections):
    """Bind both exact SysEx streams and all four decoded buffers in role order."""
    digests = (hashlib.sha256(buf).digest() for buf in (stock_bytes, build_bytes, *sections))
    return hashlib.sha256(b"".join(digests)).hexdigest()


def read_prepared(directory, stock_bytes, build_bytes):
    """A missing, changed or damaged copy falls back to decoding the two images."""
    path = pathlib.Path(directory)
    try:
        sections = tuple((path / name).read_bytes() for name in NAMES)
    except OSError:
        return None
    if fingerprint(stock_bytes, build_bytes, sections) != path.name:
        return None
    return sections


def prepare(stock_path, build_path, parent):
    stock_bytes, build_bytes = read_image(stock_path), read_image(build_path)
    sections = (*unpack(load(stock_bytes)), *unpack(load(build_bytes)))
    path = parent / fingerprint(stock_bytes, build_bytes, sections)
    path.mkdir()
    for name, buf in zip(NAMES, sections):
        (path / name).write_bytes(buf)
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("stock", "build", "directory"):
        parser.add_argument(arg, type=pathlib.Path)
    args = parser.parse_args()
    print(prepare(args.stock, args.build, args.directory.resolve()))
