# SPDX-License-Identifier: AGPL-3.0-or-later
"""Detecting the character encoding of a text file (FR-PREP-002)."""

import codecs
from pathlib import Path
from typing import Final

from datalab_parser import limits
from datalab_parser.errors import ParseError

ENCODINGS: Final = (
    "utf-8",
    "utf-8-sig",
    "utf-16",
    "utf-16-le",
    "utf-16-be",
    "windows-1252",
    "iso-8859-1",
)


def read_sample(path: Path) -> tuple[bytes, bool]:
    """The first bytes of the file, and whether there are more."""
    with path.open("rb") as handle:
        sample = handle.read(limits.DETECT_BYTES + 1)
    return sample[: limits.DETECT_BYTES], len(sample) > limits.DETECT_BYTES


def _decodes(sample: bytes, encoding: str, truncated: bool) -> bool:
    try:
        codecs.getincrementaldecoder(encoding)().decode(sample, final=not truncated)
    except UnicodeDecodeError:
        return False
    return True


def detect(sample: bytes, truncated: bool) -> str:
    """The encoding of a sample: a byte order mark, then the pattern of zero bytes of UTF-16
    without one, then strict UTF-8, and Windows-1252 (ISO 8859-1 where it has holes) otherwise."""
    if sample.startswith(codecs.BOM_UTF8):
        return "utf-8-sig"
    if sample.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if len(sample) >= 4:
        even, odd = sample[0::2], sample[1::2]
        if odd.count(0) > len(odd) * 0.3 and even.count(0) == 0:
            return "utf-16-le"
        if even.count(0) > len(even) * 0.3 and odd.count(0) == 0:
            return "utf-16-be"
    if _decodes(sample, "utf-8", truncated):
        return "utf-8"
    return "windows-1252" if _decodes(sample, "windows-1252", truncated) else "iso-8859-1"


def check(name: str) -> str:
    if name not in ENCODINGS:
        raise ParseError("invalid_option", "unsupported encoding", column="encoding")
    return name


def decode_sample(sample: bytes, encoding: str, truncated: bool) -> str:
    try:
        return codecs.getincrementaldecoder(encoding)().decode(sample, final=not truncated)
    except UnicodeDecodeError:
        raise ParseError("invalid_encoding", "the file is not valid in this encoding") from None
