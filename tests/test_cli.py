"""End-to-end tests for the png-inspector CLI."""

import json
import os
import subprocess
import sys

import pytest

from conftest import chunk, make_png, rgb_rows

SRC = os.path.join(os.path.dirname(__file__), "..", "src")


def run_cli(*args, png_bytes=None):
    env = dict(os.environ, PYTHONPATH=os.path.abspath(SRC))
    result = subprocess.run(
        [sys.executable, "-m", "png_inspector", *args],
        capture_output=True, env=env,
    )
    return result


@pytest.fixture
def png_file(tmp_path):
    pixels = [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 255)]]
    data = make_png(2, 2, rows=rgb_rows(pixels),
                    extra_chunks=[("tEXt", b"Author\x00Tester")])
    path = tmp_path / "sample.png"
    path.write_bytes(data)
    return str(path)


def test_info_text_output(png_file):
    result = run_cli("info", png_file)
    assert result.returncode == 0
    out = result.stdout.decode()
    assert "Dimensions:   2 x 2" in out
    assert "truecolour (RGB)" in out
    assert "Text entries: 1" in out


def test_info_json_output(png_file):
    result = run_cli("info", "--json", png_file)
    assert result.returncode == 0
    info = json.loads(result.stdout)
    assert info["width"] == 2 and info["height"] == 2
    assert info["color_type"] == 2
    assert info["bad_crc_chunks"] == 0


def test_chunks_lists_all_chunks(png_file):
    result = run_cli("chunks", png_file)
    assert result.returncode == 0
    out = result.stdout.decode()
    for name in ("IHDR", "tEXt", "IDAT", "IEND"):
        assert name in out
    assert "OK" in out
    assert "BAD" not in out


def test_text_lists_entries(png_file):
    result = run_cli("text", png_file)
    assert result.returncode == 0
    assert "Author (tEXt): Tester" in result.stdout.decode()


def test_decode_writes_ppm_file(png_file, tmp_path):
    out_path = tmp_path / "out.ppm"
    result = run_cli("decode", png_file, "-o", str(out_path))
    assert result.returncode == 0
    raw = out_path.read_bytes()
    assert raw.startswith(b"P6\n2 2\n255\n")
    assert raw[11:] == bytes([255, 0, 0, 0, 255, 0, 0, 0, 255,
                              255, 255, 255])


def test_check_valid_file(png_file):
    result = run_cli("check", png_file)
    assert result.returncode == 0
    assert result.stdout.decode().startswith("OK:")


def test_check_bad_crc_exits_2(tmp_path):
    good = make_png(1, 1, rows=[bytes([1, 2, 3])])
    corrupt = bytearray(good)
    idat_pos = good.find(b"IDAT")
    corrupt[idat_pos + 4] ^= 0xFF
    path = tmp_path / "bad.png"
    path.write_bytes(bytes(corrupt))
    result = run_cli("check", str(path))
    assert result.returncode == 2
    assert "INVALID" in result.stdout.decode()
    assert "CRC" in result.stdout.decode()


def test_not_a_png_exits_2(tmp_path):
    path = tmp_path / "fake.png"
    path.write_bytes(b"this is not a png file at all")
    result = run_cli("check", str(path))
    assert result.returncode == 2


def test_missing_file_exits_1():
    result = run_cli("info", "/nonexistent/nope.png")
    assert result.returncode == 1


def test_decode_to_stdout_is_valid_ppm(png_file):
    result = run_cli("decode", png_file)
    assert result.returncode == 0
    assert result.stdout.startswith(b"P6\n2 2\n255\n")
