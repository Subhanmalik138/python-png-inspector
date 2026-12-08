# png-inspector

A zero-dependency PNG inspector and decoder in pure Python. It parses the
chunk structure of a PNG file, validates CRC-32 checksums, reads embedded
metadata, and decodes the pixels — all with the standard library only.

## Why this exists

PNG looks simple from the outside — "it's just an image" — but the format is
a small binary protocol: a signature, a stream of typed chunks, a zlib
stream of filtered scanlines, and five different per-row filters. This tool
implements that protocol by hand, which makes it a compact case study in
binary parsing: big-endian integers, CRC-32 validation, bit-level sample
unpacking, and the Paeth predictor.

## Features

- **Chunk listing** — every chunk with its offset, length, type and CRC
  status; critical vs. ancillary is decoded from the case of the type letters
- **Validation** — signature, chunk structure, CRC-32 of every chunk, IHDR
  field combinations; `check` exits non-zero on any problem (CI-friendly)
- **Metadata** — `tEXt`, `zTXt` and `iTXt` text entries, `gAMA`, `pHYs`,
  `sRGB` rendering intent and `tIME` modification time
- **Decoding** — all five scanline filters (None, Sub, Up, Average, Paeth),
  all five colour types (grayscale, RGB, palette, grayscale+alpha, RGBA),
  bit depths 1/2/4/8/16, and multi-IDAT streams; output is a binary PPM (P6)
- **JSON output** for `info`, `chunks` and `text`, for scripting

Interlaced (Adam7) images are detected and reported, but their pixels are
not decoded — Adam7 reorders the image into seven passes, and supporting it
would double the decoder for a format encoders almost never produce.

## Design decisions

1. **The standard library is enough.** PNG needs CRC-32 and zlib, both of
   which Python ships. No Pillow, no dependencies to install, no supply
   chain — the whole tool is one `src/` package you can read in an afternoon.
2. **Parsing and decoding are separate layers.** `chunks.py` only knows
   about the chunk stream (offsets, CRCs); `decode.py` only knows about
   scanlines and samples; `png.py` ties them together. A CRC failure is
   reported, not fatal, at the chunk layer, so `check` can list every
   problem in one pass instead of dying on the first.
3. **Fixtures are generated, not checked in.** The tests build PNG files
   from scratch with a small encoder in `tests/conftest.py`, so every test
   case is exact and self-contained — no mystery binary blobs in the repo.
4. **Exit codes are part of the interface.** `0` = success, `1` = usage or
   missing file, `2` = invalid PNG or bad CRC, so `png-inspector check`
   drops straight into a CI pipeline.

## Usage

```bash
# Show dimensions, colour type, metadata summary
python -m png_inspector info photo.png

# Same, as JSON
python -m png_inspector info --json photo.png

# List every chunk with its CRC status
python -m png_inspector chunks photo.png

# Show embedded text metadata (tEXt / zTXt / iTXt)
python -m png_inspector text photo.png

# Validate structure and CRCs (exit code 2 on any problem)
png-inspector check photo.png

# Decode to a binary PPM file (viewable with most image tools)
png-inspector decode photo.png -o photo.ppm
```

Install the `png-inspector` command with:

```bash
pip install .
```

## Examples

```bash
$ png-inspector info logo.png
File:         logo.png
Dimensions:   512 x 512
Bit depth:    8
Colour type:  6 (truecolour + alpha (RGBA))
Interlaced:   no
Palette:      0 entries
Chunks:       7 (0 with bad CRC)
Text entries: 2
Gamma:        0.45455

$ png-inspector check logo.png
OK: logo.png is a valid PNG (7 chunks, all CRCs match)

$ png-inspector chunks logo.png
  OFFSET  TYPE    LENGTH  CRC   KIND
       8  IHDR        13  OK    critical
      33  gAMA         4  OK    ancillary
      49  tEXt        21  OK    ancillary
      82  IDAT     18432  OK    critical
   18526  IEND         0  OK    critical
```

## Running the tests

```bash
pip install pytest
python -m pytest
```

The suite (58 tests) covers chunk parsing, CRC failure, all five filters,
every colour type and bit depth, text metadata, and the CLI end to end.

## Tech stack

- Python 3.9+ (standard library only: `struct`, `zlib`, `argparse`)
- pytest for tests
