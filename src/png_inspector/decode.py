"""Decode PNG image data: zlib inflate, scanline unfiltering, pixel unpacking.

The pixel pipeline mirrors the PNG spec, in order:

1. Concatenate every IDAT chunk and inflate the single zlib stream.
2. Unfilter each scanline — every row is prefixed by one filter byte
   (None, Sub, Up, Average, Paeth) and the filter works on bytes, using the
   row above and the bytes to the left in the same row.
3. Unpack the samples into 8-bit RGB triples. This handles every colour
   type (grayscale, RGB, palette, grayscale+alpha, RGBA), bit depths
   1/2/4/8/16, and sub-byte packing (several samples per byte, MSB first).
   16-bit samples are reduced to their high byte; alpha is dropped.

Interlaced (Adam7) images are detected and reported, but not decoded —
Adam7 reorders the pixels into seven passes and is a separate pass over the
same machinery; decoding it would double this module for a format that
encoders almost never produce today.
"""

from __future__ import annotations

import zlib

from .chunks import PngError

_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
_VALID_BIT_DEPTHS = {
    0: (1, 2, 4, 8, 16),
    2: (8, 16),
    3: (1, 2, 4, 8),
    4: (8, 16),
    6: (8, 16),
}
COLOR_TYPE_NAMES = {
    0: "grayscale",
    2: "truecolour (RGB)",
    3: "indexed-colour (palette)",
    4: "grayscale + alpha",
    6: "truecolour + alpha (RGBA)",
}


def validate_ihdr(width, height, bit_depth, color_type, compression,
                  filter_method, interlace):
    """Validate an IHDR's fields against the PNG spec; raise PngError."""
    if width == 0 or height == 0:
        raise PngError(f"invalid image size {width}x{height}")
    if color_type not in _CHANNELS:
        raise PngError(f"unknown colour type {color_type}")
    if bit_depth not in _VALID_BIT_DEPTHS[color_type]:
        raise PngError(
            f"bit depth {bit_depth} is not valid for colour type {color_type}"
        )
    if compression != 0:
        raise PngError(f"unknown compression method {compression}")
    if filter_method != 0:
        raise PngError(f"unknown filter method {filter_method}")
    if interlace not in (0, 1):
        raise PngError(f"unknown interlace method {interlace}")


def _paeth(a: int, b: int, c: int) -> int:
    """Paeth predictor: the neighbour closest to a + b - c."""
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw: bytes, height: int, stride: int, bpp: int) -> bytes:
    """Reverse the per-row filters; return the concatenated raw scanlines."""
    out = bytearray()
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        if pos + stride + 1 > len(raw):
            raise PngError(f"IDAT data ends mid-row at scanline {y}")
        filter_type = raw[pos]
        pos += 1
        row = bytearray(raw[pos : pos + stride])
        pos += stride
        if filter_type == 0:
            pass
        elif filter_type == 1:  # Sub: add the byte bpp positions to the left
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filter_type == 2:  # Up: add the byte above
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif filter_type == 3:  # Average: add the mean of left and above
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif filter_type == 4:  # Paeth: add the Paeth predictor
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(a, b, c)) & 0xFF
        else:
            raise PngError(f"unknown filter type {filter_type} on row {y}")
        out += row
        prev = row
    return bytes(out)


def _unpack_samples(row: bytes, width: int, bit_depth: int, channels: int):
    """Yield per-pixel sample tuples from one raw scanline."""
    if bit_depth == 8:
        samples = list(row)
    elif bit_depth == 16:
        samples = list(row[0::2])  # high byte of each 16-bit sample
    else:  # 1, 2 or 4 bits: several samples packed per byte, MSB first
        mask = (1 << bit_depth) - 1
        samples = []
        for x in range(width * channels):
            bit_pos = x * bit_depth
            byte = row[bit_pos // 8]
            shift = 8 - bit_depth - (bit_pos % 8)
            samples.append((byte >> shift) & mask)
    for x in range(width):
        yield tuple(samples[x * channels : (x + 1) * channels])


def _rows_to_rgb(rows: bytes, width: int, height: int, bit_depth: int,
                color_type: int, palette):
    """Convert raw scanlines to a flat byte string of RGB triples."""
    channels = _CHANNELS[color_type]
    bits_per_pixel = channels * bit_depth
    stride = (width * bits_per_pixel + 7) // 8
    # Sub-byte grayscale samples (1/2/4-bit) are stretched to the 0-255
    # range; palette indices are left as-is.
    gray_scale = 255 // ((1 << bit_depth) - 1) if bit_depth < 8 else 1
    rgb = bytearray()
    for y in range(height):
        row = rows[y * stride : (y + 1) * stride]
        for samples in _unpack_samples(row, width, bit_depth, channels):
            if color_type == 0:  # grayscale
                v = samples[0] * gray_scale
                rgb += bytes((v, v, v))
            elif color_type == 2:  # RGB
                rgb += bytes(samples[:3])
            elif color_type == 3:  # palette index
                index = samples[0]
                if palette is None:
                    raise PngError("indexed-colour image has no PLTE chunk")
                if index >= len(palette):
                    raise PngError(
                        f"palette index {index} out of range "
                        f"({len(palette)} entries)"
                    )
                rgb += bytes(palette[index])
            elif color_type == 4:  # grayscale + alpha (alpha dropped)
                rgb += bytes((samples[0], samples[0], samples[0]))
            else:  # color_type == 6, RGBA (alpha dropped)
                rgb += bytes(samples[:3])
    return bytes(rgb)


def decode_pixels(width, height, bit_depth, color_type, interlace,
                  palette, idat_data: bytes) -> bytes:
    """Decode IDAT data into RGB bytes (3 bytes per pixel, row-major)."""
    if interlace == 1:
        raise PngError(
            "interlaced (Adam7) images are detected but not decoded"
        )
    channels = _CHANNELS[color_type]
    bits_per_pixel = channels * bit_depth
    stride = (width * bits_per_pixel + 7) // 8
    try:
        raw = zlib.decompress(idat_data)
    except zlib.error as exc:
        raise PngError(f"IDAT zlib stream is corrupt: {exc}") from exc
    if len(raw) < height * (stride + 1):
        raise PngError("IDAT data is shorter than the image requires")
    # Bytes-per-pixel for filtering: ceil(bits_per_pixel / 8), at least 1.
    bpp = max(1, (bits_per_pixel + 7) // 8)
    rows = _unfilter(raw, height, stride, bpp)
    return _rows_to_rgb(rows, width, height, bit_depth, color_type, palette)
