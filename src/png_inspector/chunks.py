"""PNG chunk parsing: the 8-byte signature, chunk iteration and CRC-32 checks.

A PNG file is the 8-byte signature followed by a sequence of chunks. Every
chunk is ``length (4 bytes, big-endian) | type (4 ASCII letters) | data |
CRC-32 (4 bytes)`` over the type + data. The case of each letter in the type
carries meaning (critical/ancillary, public/private, safe-to-copy), which is
why the parser keeps the raw type string instead of normalising it.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PngError(ValueError):
    """Raised when a file is not a valid PNG or is structurally broken."""


@dataclass(frozen=True)
class Chunk:
    """One PNG chunk, with its stored CRC already verified."""

    type: str
    data: bytes
    offset: int  # offset of the chunk's length field in the file
    crc_ok: bool
    crc_stored: int

    @property
    def length(self) -> int:
        return len(self.data)

    @property
    def ancillary(self) -> bool:
        """First letter lowercase: chunk is optional, not required to decode."""
        return self.type[0].islower()

    @property
    def critical(self) -> bool:
        return not self.ancillary

    @property
    def private(self) -> bool:
        """Second letter lowercase: privately defined chunk type."""
        return self.type[1].islower()

    @property
    def reserved_ok(self) -> bool:
        """Third letter must be uppercase in a valid PNG (reserved bit)."""
        return self.type[2].isupper()

    @property
    def safe_to_copy(self) -> bool:
        """Fourth letter lowercase: safe to copy when the image is edited."""
        return self.type[3].islower()


def iter_chunks(data: bytes):
    """Yield the chunks of a PNG file in order, validating structure.

    Raises PngError on a bad signature, a truncated chunk or a malformed
    chunk type. A bad CRC does not raise here — it is reported on the chunk
    (``chunk.crc_ok``) so callers can decide how strict to be.
    """
    if len(data) < 8 or data[:8] != PNG_SIGNATURE:
        raise PngError("not a PNG file: bad 8-byte signature")
    pos = 8
    seen_iend = False
    while pos < len(data):
        if pos + 8 > len(data):
            raise PngError(f"truncated chunk header at offset {pos}")
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        raw_type = data[pos + 4 : pos + 8]
        try:
            name = raw_type.decode("ascii")
        except UnicodeDecodeError:
            raise PngError(f"non-ASCII chunk type at offset {pos}")
        if not name.isalpha():
            raise PngError(f"invalid chunk type {name!r} at offset {pos}")
        end = pos + 8 + length + 4
        if end > len(data):
            raise PngError(f"truncated {name} chunk at offset {pos}")
        payload = data[pos + 8 : pos + 8 + length]
        (crc_stored,) = struct.unpack(">I", data[pos + 8 + length : end])
        crc_ok = (zlib.crc32(raw_type + payload) & 0xFFFFFFFF) == crc_stored
        yield Chunk(name, payload, pos, crc_ok, crc_stored)
        pos = end
        if name == "IEND":
            seen_iend = True
            break
    if not seen_iend:
        raise PngError("missing IEND chunk: file is truncated")
