"""Tests for metadata parsing and the high-level PngImage model."""

import struct
import zlib

import pytest

from conftest import chunk, make_png, rgb_rows
from png_inspector.chunks import PngError
from png_inspector.png import PngImage


def test_ihdr_fields_parsed():
    data = make_png(320, 240, color_type=6, bit_depth=8)
    image = PngImage.from_bytes(data)
    assert image.ihdr.width == 320
    assert image.ihdr.height == 240
    assert image.ihdr.color_type_name == "truecolour + alpha (RGBA)"
    assert not image.ihdr.interlaced


def test_text_chunk_parsed():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])],
                    extra_chunks=[("tEXt", b"Author\x00Subhan Malik")])
    image = PngImage.from_bytes(data)
    assert len(image.texts) == 1
    entry = image.texts[0]
    assert entry.keyword == "Author"
    assert entry.text == "Subhan Malik"
    assert entry.source == "tEXt"
    assert not entry.compressed


def test_ztext_chunk_decompressed():
    payload = b"Comment\x00\x00" + zlib.compress(b"hello compressed world")
    data = make_png(1, 1, rows=[bytes([1, 2, 3])],
                    extra_chunks=[("zTXt", payload)])
    image = PngImage.from_bytes(data)
    assert image.texts[0].text == "hello compressed world"
    assert image.texts[0].compressed


def test_itext_chunk_with_language():
    payload = (b"Title\x00\x00\x00en\x00Translated Title\x00"
               b"An English title")
    data = make_png(1, 1, rows=[bytes([1, 2, 3])],
                    extra_chunks=[("iTXt", payload)])
    image = PngImage.from_bytes(data)
    entry = image.texts[0]
    assert entry.keyword == "Title"
    assert entry.text == "An English title"
    assert entry.language == "en"
    assert entry.translated_keyword == "Translated Title"


def test_itext_compressed_text():
    payload = (b"Note\x00\x01\x00\x00\x00"
               + zlib.compress("compressed iTXt".encode()))
    data = make_png(1, 1, rows=[bytes([1, 2, 3])],
                    extra_chunks=[("iTXt", payload)])
    image = PngImage.from_bytes(data)
    assert image.texts[0].text == "compressed iTXt"
    assert image.texts[0].compressed


def test_gamma_and_phys_and_srgb():
    extra = [
        ("gAMA", struct.pack(">I", 45455)),
        ("pHYs", struct.pack(">IIB", 2835, 2835, 1)),
        ("sRGB", bytes([0])),
    ]
    data = make_png(1, 1, rows=[bytes([1, 2, 3])], extra_chunks=extra)
    image = PngImage.from_bytes(data)
    assert image.gamma == pytest.approx(0.45455)
    assert image.physical == {"x_per_unit": 2835, "y_per_unit": 2835,
                              "unit": 1}
    assert image.srgb_intent == 0


def test_time_chunk_parsed():
    extra = [("tIME", struct.pack(">HBBBBB", 2026, 12, 8, 11, 0, 0))]
    data = make_png(1, 1, rows=[bytes([1, 2, 3])], extra_chunks=extra)
    image = PngImage.from_bytes(data)
    assert image.modified == (2026, 12, 8, 11, 0, 0)


def test_check_clean_file_has_no_problems():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])])
    assert PngImage.from_bytes(data).check() == []


def test_check_reports_bad_crc():
    good = make_png(1, 1, rows=[bytes([1, 2, 3])])
    corrupt = bytearray(good)
    idat_pos = good.find(b"IDAT")
    corrupt[idat_pos + 4] ^= 0xFF
    problems = PngImage.from_bytes(bytes(corrupt)).check()
    assert len(problems) == 1
    assert "IDAT" in problems[0] and "CRC" in problems[0]


def test_check_reports_interlaced():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])], interlace=1)
    problems = PngImage.from_bytes(data).check()
    assert any("interlaced" in p for p in problems)


def test_first_chunk_must_be_ihdr():
    data = (b"\x89PNG\r\n\x1a\n" + chunk("tEXt", b"A\x00B")
            + chunk("IEND", b""))
    with pytest.raises(PngError, match="IHDR"):
        PngImage.from_bytes(data)


def test_no_idat_rejected():
    data = (b"\x89PNG\r\n\x1a\n"
            + chunk("IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk("IEND", b""))
    with pytest.raises(PngError, match="IDAT"):
        PngImage.from_bytes(data)


def test_write_ppm(tmp_path):
    pixels = [[(255, 0, 0), (0, 255, 0)]]
    data = make_png(2, 1, rows=rgb_rows(pixels))
    image = PngImage.from_bytes(data)
    out = tmp_path / "out.ppm"
    image.write_ppm(str(out))
    raw = out.read_bytes()
    assert raw == b"P6\n2 1\n255\n\xff\x00\x00\x00\xff\x00"


def test_from_file_round_trip(tmp_path):
    pixels = [[(9, 8, 7)]]
    data = make_png(1, 1, rows=rgb_rows(pixels))
    path = tmp_path / "test.png"
    path.write_bytes(data)
    image = PngImage.from_file(str(path))
    assert image.decode() == bytes([9, 8, 7])
