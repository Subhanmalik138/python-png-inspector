"""Tests for chunk parsing, CRC-32 validation and structural errors."""

import struct
import zlib

import pytest

from conftest import SIGNATURE, chunk, make_png
from png_inspector.chunks import PngError, iter_chunks


def test_valid_file_yields_all_chunks_in_order():
    data = make_png(2, 1, rows=[bytes([1, 2, 3, 4, 5, 6])])
    types = [c.type for c in iter_chunks(data)]
    assert types == ["IHDR", "IDAT", "IEND"]


def test_chunk_fields_and_crc():
    data = make_png(1, 1, rows=[bytes([9, 8, 7])])
    chunks = list(iter_chunks(data))
    ihdr = chunks[0]
    assert ihdr.length == 13
    assert ihdr.crc_ok
    assert ihdr.critical
    assert not ihdr.ancillary
    assert not ihdr.private
    assert ihdr.reserved_ok
    assert not ihdr.safe_to_copy


def test_ancillary_chunk_flags():
    # tEXt: ancillary (lowercase t), safe to copy (lowercase t at the end).
    data = make_png(1, 1, rows=[bytes([0, 0, 0])],
                    extra_chunks=[("tEXt", b"Key\x00Value")])
    chunks = list(iter_chunks(data))
    text = chunks[1]
    assert text.type == "tEXt"
    assert text.ancillary
    assert not text.critical
    assert text.safe_to_copy


def test_bad_signature_rejected():
    with pytest.raises(PngError, match="signature"):
        list(iter_chunks(b"not a png at all........"))


def test_short_file_rejected():
    with pytest.raises(PngError):
        list(iter_chunks(b"\x89PNG"))


def test_bad_crc_is_reported_not_raised():
    good = make_png(1, 1, rows=[bytes([1, 2, 3])])
    # Corrupt the IDAT payload byte without touching its stored CRC.
    corrupt = bytearray(good)
    idat_pos = good.find(b"IDAT")
    corrupt[idat_pos + 4] ^= 0xFF
    chunks = list(iter_chunks(bytes(corrupt)))
    idat = [c for c in chunks if c.type == "IDAT"][0]
    assert not idat.crc_ok
    assert chunks[0].crc_ok  # IHDR untouched


def test_truncated_chunk_raises():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])])
    with pytest.raises(PngError, match="truncated"):
        list(iter_chunks(data[:-5]))


def test_missing_iend_raises():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])])
    without_iend = data[: -len(chunk("IEND", b""))]
    with pytest.raises(PngError, match="IEND"):
        list(iter_chunks(without_iend))


def test_non_ascii_chunk_type_raises():
    bad = SIGNATURE + struct.pack(">I", 0) + b"\x01\x02\x03\x04" + struct.pack(">I", 0)
    with pytest.raises(PngError):
        list(iter_chunks(bad))


def test_chunk_offsets_are_file_offsets():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])])
    chunks = list(iter_chunks(data))
    assert chunks[0].offset == 8
    assert chunks[1].offset == 8 + 8 + 13 + 4
    assert data[chunks[1].offset + 4 : chunks[1].offset + 8] == b"IDAT"
