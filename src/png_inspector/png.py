"""High-level PNG model: parse a file into chunks, header and metadata."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from .chunks import Chunk, PngError, iter_chunks
from .decode import (
    COLOR_TYPE_NAMES,
    decode_pixels,
    validate_ihdr,
)


@dataclass
class Ihdr:
    width: int
    height: int
    bit_depth: int
    color_type: int
    compression: int
    filter_method: int
    interlace: int

    @property
    def color_type_name(self) -> str:
        return COLOR_TYPE_NAMES.get(self.color_type, f"unknown ({self.color_type})")

    @property
    def interlaced(self) -> bool:
        return self.interlace == 1


@dataclass
class TextEntry:
    """A text metadata entry from tEXt, zTXt or iTXt."""

    keyword: str
    text: str
    source: str  # chunk type the entry came from
    language: str = ""
    translated_keyword: str = ""
    compressed: bool = False


@dataclass
class PngImage:
    """A parsed PNG file: header, chunk list, palette and metadata."""

    ihdr: Ihdr
    chunks: list
    palette: list = field(default_factory=list)  # [(r, g, b), ...]
    texts: list = field(default_factory=list)
    gamma: float | None = None  # from gAMA, as a float (e.g. 0.45455)
    physical: dict | None = None  # from pHYs: pixels-per-unit + unit
    srgb_intent: int | None = None  # from sRGB: rendering intent 0-3
    modified: tuple | None = None  # from tIME: (year, month, day, h, m, s)
    idat: bytes = b""

    # -- construction ----------------------------------------------------
    @classmethod
    def from_bytes(cls, data: bytes) -> "PngImage":
        chunks = list(iter_chunks(data))
        if not chunks or chunks[0].type != "IHDR":
            raise PngError("first chunk is not IHDR")
        if len(chunks[0].data) != 13:
            raise PngError("IHDR chunk must be 13 bytes")
        (width, height, bit_depth, color_type, compression,
         filter_method, interlace) = struct.unpack(">IIBBBBB", chunks[0].data)
        validate_ihdr(width, height, bit_depth, color_type,
                      compression, filter_method, interlace)
        image = cls(ihdr=Ihdr(width, height, bit_depth, color_type,
                              compression, filter_method, interlace),
                    chunks=chunks)
        image._collect(chunks)
        return image

    @classmethod
    def from_file(cls, path: str) -> "PngImage":
        with open(path, "rb") as fh:
            return cls.from_bytes(fh.read())

    def _collect(self, chunks):
        idat_parts = []
        for chunk in chunks:
            if chunk.type == "PLTE":
                if len(chunk.data) % 3:
                    raise PngError("PLTE chunk length is not a multiple of 3")
                self.palette = [
                    tuple(chunk.data[i : i + 3])
                    for i in range(0, len(chunk.data), 3)
                ]
            elif chunk.type == "IDAT":
                idat_parts.append(chunk.data)
            elif chunk.type == "tEXt":
                self.texts.append(_parse_text(chunk.data))
            elif chunk.type == "zTXt":
                self.texts.append(_parse_ztext(chunk.data))
            elif chunk.type == "iTXt":
                self.texts.append(_parse_itext(chunk.data))
            elif chunk.type == "gAMA" and len(chunk.data) == 4:
                (gamma,) = struct.unpack(">I", chunk.data)
                self.gamma = gamma / 100000
            elif chunk.type == "pHYs" and len(chunk.data) == 9:
                x, y, unit = struct.unpack(">IIB", chunk.data)
                self.physical = {"x_per_unit": x, "y_per_unit": y, "unit": unit}
            elif chunk.type == "sRGB" and len(chunk.data) == 1:
                self.srgb_intent = chunk.data[0]
            elif chunk.type == "tIME" and len(chunk.data) == 7:
                self.modified = struct.unpack(">HBBBBB", chunk.data)
        self.idat = b"".join(idat_parts)
        if self.ihdr.color_type == 3 and not self.palette:
            raise PngError("indexed-colour image has no PLTE chunk")
        if not self.idat:
            raise PngError("no IDAT chunk: image has no pixel data")

    # -- validation ------------------------------------------------------
    def check(self) -> list:
        """Return a list of problems; an empty list means the file is clean."""
        problems = []
        for chunk in self.chunks:
            if not chunk.crc_ok:
                problems.append(
                    f"{chunk.type} chunk at offset {chunk.offset} "
                    "has a bad CRC-32"
                )
            if not chunk.reserved_ok:
                problems.append(
                    f"{chunk.type} chunk at offset {chunk.offset} "
                    "has a bad reserved bit (third letter must be uppercase)"
                )
        if self.ihdr.interlaced:
            problems.append(
                "interlaced (Adam7) image: header is valid, "
                "but this tool does not decode interlaced pixels"
            )
        return problems

    # -- decoding --------------------------------------------------------
    def decode(self) -> bytes:
        """Decode the image to RGB bytes (3 bytes per pixel, row-major)."""
        return decode_pixels(
            self.ihdr.width, self.ihdr.height, self.ihdr.bit_depth,
            self.ihdr.color_type, self.ihdr.interlace,
            self.palette or None, self.idat,
        )

    def write_ppm(self, path: str) -> None:
        """Write the decoded image as a binary PPM (P6) file."""
        rgb = self.decode()
        header = (
            f"P6\n{self.ihdr.width} {self.ihdr.height}\n255\n".encode("ascii")
        )
        with open(path, "wb") as fh:
            fh.write(header)
            fh.write(rgb)


def _split_null(data: bytes, start: int = 0):
    """Split ``data`` at the first NUL from ``start``; return (head, rest)."""
    end = data.find(b"\x00", start)
    if end == -1:
        raise PngError("text chunk is missing its NUL separator")
    return data[start:end], data[end + 1 :]


def _parse_text(data: bytes) -> TextEntry:
    keyword, text = _split_null(data)
    return TextEntry(
        keyword=keyword.decode("latin-1"),
        text=text.decode("latin-1"),
        source="tEXt",
    )


def _parse_ztext(data: bytes) -> TextEntry:
    keyword, rest = _split_null(data)
    if not rest or rest[0] != 0:
        raise PngError("zTXt chunk has an unknown compression method")
    try:
        text = zlib.decompress(rest[1:]).decode("latin-1")
    except zlib.error as exc:
        raise PngError(f"zTXt chunk has corrupt compressed text: {exc}") from exc
    return TextEntry(
        keyword=keyword.decode("latin-1"),
        text=text,
        source="zTXt",
        compressed=True,
    )


def _parse_itext(data: bytes) -> TextEntry:
    keyword, rest = _split_null(data)
    if len(rest) < 2:
        raise PngError("iTXt chunk is truncated")
    compression_flag, compression_method = rest[0], rest[1]
    if compression_flag not in (0, 1) or compression_method != 0:
        raise PngError("iTXt chunk has an unknown compression method")
    language, rest = _split_null(rest, 2)
    translated, text_bytes = _split_null(rest)
    if compression_flag:
        try:
            text_bytes = zlib.decompress(text_bytes)
        except zlib.error as exc:
            raise PngError(
                f"iTXt chunk has corrupt compressed text: {exc}"
            ) from exc
    return TextEntry(
        keyword=keyword.decode("utf-8", "replace"),
        text=text_bytes.decode("utf-8", "replace"),
        source="iTXt",
        language=language.decode("utf-8", "replace"),
        translated_keyword=translated.decode("utf-8", "replace"),
        compressed=bool(compression_flag),
    )
