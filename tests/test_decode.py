"""Tests for scanline unfiltering and pixel decoding."""

import pytest

from conftest import gray_rows, make_png, rgb_rows
from png_inspector.chunks import PngError
from png_inspector.png import PngImage


def decode(data: bytes) -> bytes:
    return PngImage.from_bytes(data).decode()


def test_rgb_none_filter():
    pixels = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 255)]]
    data = make_png(2, 2, rows=rgb_rows(pixels))
    assert decode(data) == b"\xff\x00\x00\x00\xff\x00\x00\x00\xff\xff\xff\xff"


@pytest.mark.parametrize("filter_type", [0, 1, 2, 3, 4])
def test_all_filters_round_trip(filter_type):
    pixels = [
        [(10, 20, 30), (200, 150, 100), (0, 0, 0)],
        [(255, 255, 0), (17, 34, 51), (99, 88, 77)],
        [(5, 5, 5), (250, 1, 128), (64, 64, 64)],
    ]
    data = make_png(3, 3, rows=rgb_rows(pixels),
                    filters=[filter_type] * 3)
    expected = b"".join(bytes(p) for row in pixels for p in row)
    assert decode(data) == expected


def test_mixed_filters_per_row():
    pixels = [[(1, 2, 3), (4, 5, 6)], [(7, 8, 9), (10, 11, 12)]]
    data = make_png(2, 2, rows=rgb_rows(pixels), filters=[4, 1])
    assert decode(data) == bytes(range(1, 13))


def test_grayscale_8bit_expands_to_rgb():
    data = make_png(3, 1, color_type=0, rows=gray_rows([[0, 128, 255]]))
    assert decode(data) == bytes([0, 0, 0, 128, 128, 128, 255, 255, 255])


def test_grayscale_1bit_scales_to_black_white():
    # 8 pixels of 1 bit each in one byte: 10110010
    data = make_png(8, 1, color_type=0, bit_depth=1,
                    rows=[bytes([0b10110010])])
    expected = b"".join(
        bytes([v, v, v]) for v in [255, 0, 255, 255, 0, 0, 255, 0]
    )
    assert decode(data) == expected


def test_grayscale_4bit_scales():
    # Two 4-bit samples per byte: 0x0F -> 0 and 255.
    data = make_png(2, 1, color_type=0, bit_depth=4, rows=[bytes([0x0F])])
    assert decode(data) == bytes([0, 0, 0, 255, 255, 255])


def test_palette_image():
    palette = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
    data = make_png(3, 1, color_type=3, rows=[bytes([0, 1, 2])],
                    palette=palette)
    assert decode(data) == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255])


def test_palette_2bit_indices():
    palette = [(10, 20, 30), (40, 50, 60), (70, 80, 90), (100, 110, 120)]
    # Four 2-bit indices in one byte: 0,1,2,3
    data = make_png(4, 1, color_type=3, bit_depth=2,
                    rows=[bytes([0b00011011])], palette=palette)
    assert decode(data) == bytes([10, 20, 30, 40, 50, 60, 70, 80, 90,
                                  100, 110, 120])


def test_palette_index_out_of_range():
    data = make_png(1, 1, color_type=3, rows=[bytes([5])],
                    palette=[(0, 0, 0)])
    with pytest.raises(PngError, match="palette index"):
        decode(data)


def test_indexed_without_palette_rejected():
    data = make_png(1, 1, color_type=3, rows=[bytes([0])])
    with pytest.raises(PngError, match="PLTE"):
        PngImage.from_bytes(data)


def test_rgba_drops_alpha():
    rows = [bytes([10, 20, 30, 255, 40, 50, 60, 0])]
    data = make_png(2, 1, color_type=6, rows=rows)
    assert decode(data) == bytes([10, 20, 30, 40, 50, 60])


def test_gray_alpha_drops_alpha():
    rows = [bytes([200, 128, 50, 255])]
    data = make_png(2, 1, color_type=4, rows=rows)
    assert decode(data) == bytes([200, 200, 200, 50, 50, 50])


def test_16bit_rgb_uses_high_byte():
    rows = [bytes([0x12, 0x34, 0xAB, 0xCD, 0xFF, 0x01])]
    data = make_png(1, 1, color_type=2, bit_depth=16, rows=rows)
    assert decode(data) == bytes([0x12, 0xAB, 0xFF])


def test_split_idat_concatenated():
    pixels = [[(1, 2, 3), (4, 5, 6)]]
    data = make_png(2, 1, rows=rgb_rows(pixels), split_idat=True)
    assert decode(data) == bytes([1, 2, 3, 4, 5, 6])


def test_corrupt_zlib_rejected():
    data = bytearray(make_png(1, 1, rows=[bytes([1, 2, 3])]))
    idat_pos = bytes(data).find(b"IDAT")
    data[idat_pos + 10] ^= 0xFF  # inside the compressed stream
    with pytest.raises(PngError, match="zlib"):
        decode(bytes(data))


def test_interlaced_detected_but_not_decoded():
    data = make_png(1, 1, rows=[bytes([1, 2, 3])], interlace=1)
    image = PngImage.from_bytes(data)
    assert image.ihdr.interlaced
    with pytest.raises(PngError, match="interlaced"):
        image.decode()


def test_unknown_filter_type_rejected():
    pixels = [[(1, 2, 3)]]
    data = make_png(1, 1, rows=rgb_rows(pixels), filters=[9])
    with pytest.raises(PngError, match="filter type"):
        decode(data)


def test_invalid_color_type_rejected():
    data = make_png(1, 1, color_type=1, rows=[bytes([0])])
    with pytest.raises(PngError, match="colour type"):
        PngImage.from_bytes(data)


def test_invalid_bit_depth_for_color_type_rejected():
    # 16-bit palette images do not exist.
    data = make_png(1, 1, color_type=3, bit_depth=16, rows=[bytes([0, 0])],
                    palette=[(0, 0, 0)])
    with pytest.raises(PngError, match="bit depth"):
        PngImage.from_bytes(data)


def test_zero_size_rejected():
    with pytest.raises(PngError):
        PngImage.from_bytes(make_png(0, 1, rows=[b""]))
