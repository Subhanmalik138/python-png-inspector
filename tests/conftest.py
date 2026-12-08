"""Test helpers: a minimal PNG encoder so fixtures are built from scratch.

The encoder takes raw (unfiltered) scanlines, applies a chosen filter per
row, compresses with zlib and wraps everything in correctly-CRC'd chunks.
Tests therefore exercise the decoder against known-good bytes without
depending on any real PNG file on disk.
"""

from __future__ import annotations

import struct
import zlib

from png_inspector.decode import _paeth

SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def chunk(ctype: str, data: bytes) -> bytes:
    raw = ctype.encode("ascii")
    return (
        struct.pack(">I", len(data))
        + raw
        + data
        + struct.pack(">I", zlib.crc32(raw + data) & 0xFFFFFFFF)
    )


def _filter_row(filter_type: int, row: bytes, prev: bytes, bpp: int) -> bytes:
    """Apply one PNG filter to a raw scanline (the encoder direction)."""
    out = bytearray(row)
    if filter_type not in (0, 1, 2, 3, 4):
        # Unknown filter: pass the row through untouched so the decoder's
        # own validation is what the test exercises.
        return bytes([filter_type]) + bytes(out)
    if filter_type == 0:
        pass
    elif filter_type == 1:
        for i in range(len(row) - 1, bpp - 1, -1):
            out[i] = (row[i] - row[i - bpp]) & 0xFF
    elif filter_type == 2:
        for i in range(len(row)):
            out[i] = (row[i] - prev[i]) & 0xFF
    elif filter_type == 3:
        for i in range(len(row)):
            a = row[i - bpp] if i >= bpp else 0
            out[i] = (row[i] - ((a + prev[i]) >> 1)) & 0xFF
    elif filter_type == 4:
        for i in range(len(row)):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            out[i] = (row[i] - _paeth(a, b, c)) & 0xFF
    else:
        raise ValueError(filter_type)
    return bytes([filter_type]) + bytes(out)


def make_png(width, height, color_type=2, bit_depth=8, rows=None,
             filters=None, palette=None, extra_chunks=(), interlace=0,
             split_idat=False):
    """Build a complete PNG file from raw scanline bytes.

    ``rows`` is a list of raw scanlines (no filter byte, no padding).
    ``filters`` is a list of filter types, one per row (default: all None).
    ``extra_chunks`` is a list of (type, data) tuples inserted before IDAT.
    """
    # Unknown colour types fall back to 1 channel so the file can still be
    # built; the decoder's IHDR validation is what rejects them.
    channels = CHANNELS.get(color_type, 1)
    bits_per_pixel = channels * bit_depth
    stride = (width * bits_per_pixel + 7) // 8
    if rows is None:
        rows = [bytes(stride) for _ in range(height)]
    if filters is None:
        filters = [0] * height
    bpp = max(1, (bits_per_pixel + 7) // 8)
    filtered = bytearray()
    prev = bytes(stride)
    for row, ftype in zip(rows, filters):
        filtered += _filter_row(ftype, row, prev, bpp)
        prev = row
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type,
                       0, 0, interlace)
    out = bytearray(SIGNATURE)
    out += chunk("IHDR", ihdr)
    if palette is not None:
        out += chunk("PLTE", b"".join(bytes(p) for p in palette))
    for ctype, data in extra_chunks:
        out += chunk(ctype, data)
    idat = zlib.compress(bytes(filtered))
    if split_idat:
        half = len(idat) // 2
        out += chunk("IDAT", idat[:half])
        out += chunk("IDAT", idat[half:])
    else:
        out += chunk("IDAT", idat)
    out += chunk("IEND", b"")
    return bytes(out)


def rgb_rows(pixels):
    """Convert a list of rows of (r, g, b) tuples to raw RGB scanlines."""
    return [b"".join(bytes(p) for p in row) for row in pixels]


def gray_rows(values):
    """Convert a list of rows of gray values to raw scanlines."""
    return [bytes(row) for row in values]
