"""Command-line interface: info, chunks, text, decode, check."""

from __future__ import annotations

import argparse
import json
import sys

from .chunks import PngError
from .png import PngImage

__version__ = "1.0.0"


def _load(path: str) -> PngImage:
    try:
        return PngImage.from_file(path)
    except FileNotFoundError:
        print(f"png-inspector: no such file: {path}", file=sys.stderr)
        raise SystemExit(1)
    except (PngError, OSError) as exc:
        print(f"png-inspector: {exc}", file=sys.stderr)
        raise SystemExit(2)


def _cmd_info(args) -> int:
    image = _load(args.file)
    ihdr = image.ihdr
    bad_crc = sum(1 for c in image.chunks if not c.crc_ok)
    info = {
        "file": args.file,
        "width": ihdr.width,
        "height": ihdr.height,
        "bit_depth": ihdr.bit_depth,
        "color_type": ihdr.color_type,
        "color_type_name": ihdr.color_type_name,
        "interlaced": ihdr.interlaced,
        "palette_entries": len(image.palette),
        "chunks": len(image.chunks),
        "bad_crc_chunks": bad_crc,
        "text_entries": len(image.texts),
        "gamma": image.gamma,
        "srgb_intent": image.srgb_intent,
    }
    if args.json:
        print(json.dumps(info, indent=2))
        return 0
    print(f"File:         {args.file}")
    print(f"Dimensions:   {ihdr.width} x {ihdr.height}")
    print(f"Bit depth:    {ihdr.bit_depth}")
    print(f"Colour type:  {ihdr.color_type} ({ihdr.color_type_name})")
    print(f"Interlaced:   {'yes (Adam7)' if ihdr.interlaced else 'no'}")
    print(f"Palette:      {len(image.palette)} entries")
    print(f"Chunks:       {len(image.chunks)} ({bad_crc} with bad CRC)")
    print(f"Text entries: {len(image.texts)}")
    if image.gamma is not None:
        print(f"Gamma:        {image.gamma}")
    if image.srgb_intent is not None:
        print(f"sRGB intent:  {image.srgb_intent}")
    if image.physical is not None:
        unit = "metre" if image.physical["unit"] == 1 else "unknown unit"
        print(
            f"Density:      {image.physical['x_per_unit']} x "
            f"{image.physical['y_per_unit']} pixels per {unit}"
        )
    if image.modified is not None:
        y, mo, d, h, mi, s = image.modified
        print(f"Modified:     {y:04d}-{mo:02d}-{d:02d} {h:02d}:{mi:02d}:{s:02d} UTC")
    return 0


def _cmd_chunks(args) -> int:
    image = _load(args.file)
    if args.json:
        rows = [
            {
                "offset": c.offset,
                "type": c.type,
                "length": c.length,
                "crc_ok": c.crc_ok,
                "critical": c.critical,
                "ancillary": c.ancillary,
                "safe_to_copy": c.safe_to_copy,
            }
            for c in image.chunks
        ]
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{'OFFSET':>8}  {'TYPE':<5} {'LENGTH':>8}  {'CRC':<4}  KIND")
    for c in image.chunks:
        kind = "critical" if c.critical else "ancillary"
        crc = "OK" if c.crc_ok else "BAD"
        print(f"{c.offset:>8}  {c.type:<5} {c.length:>8}  {crc:<4}  {kind}")
    return 0


def _cmd_text(args) -> int:
    image = _load(args.file)
    if not image.texts:
        print("No text metadata found.")
        return 0
    if args.json:
        rows = [
            {
                "keyword": t.keyword,
                "text": t.text,
                "source": t.source,
                "language": t.language,
                "compressed": t.compressed,
            }
            for t in image.texts
        ]
        print(json.dumps(rows, indent=2))
        return 0
    for entry in image.texts:
        lang = f" [{entry.language}]" if entry.language else ""
        print(f"{entry.keyword}{lang} ({entry.source}): {entry.text}")
    return 0


def _cmd_decode(args) -> int:
    image = _load(args.file)
    try:
        rgb = image.decode()
    except PngError as exc:
        print(f"png-inspector: cannot decode: {exc}", file=sys.stderr)
        return 2
    header = (
        f"P6\n{image.ihdr.width} {image.ihdr.height}\n255\n".encode("ascii")
    )
    if args.output:
        with open(args.output, "wb") as fh:
            fh.write(header)
            fh.write(rgb)
        print(f"Wrote {args.output} ({image.ihdr.width}x{image.ihdr.height})")
    else:
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.write(rgb)
    return 0


def _cmd_check(args) -> int:
    try:
        image = PngImage.from_file(args.file)
    except FileNotFoundError:
        print(f"png-inspector: no such file: {args.file}", file=sys.stderr)
        return 1
    except PngError as exc:
        print(f"INVALID: {exc}")
        return 2
    problems = image.check()
    if not problems:
        print(f"OK: {args.file} is a valid PNG "
              f"({len(image.chunks)} chunks, all CRCs match)")
        return 0
    print(f"INVALID: {args.file}")
    for problem in problems:
        print(f"  - {problem}")
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="png-inspector",
        description="Inspect and decode PNG files without any dependencies.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="show image dimensions and metadata")
    p_info.add_argument("file")
    p_info.add_argument("--json", action="store_true", help="emit JSON")
    p_info.set_defaults(func=_cmd_info)

    p_chunks = sub.add_parser("chunks", help="list every chunk with CRC status")
    p_chunks.add_argument("file")
    p_chunks.add_argument("--json", action="store_true", help="emit JSON")
    p_chunks.set_defaults(func=_cmd_chunks)

    p_text = sub.add_parser("text", help="show embedded text metadata")
    p_text.add_argument("file")
    p_text.add_argument("--json", action="store_true", help="emit JSON")
    p_text.set_defaults(func=_cmd_text)

    p_decode = sub.add_parser(
        "decode", help="decode the image to a binary PPM (P6) file"
    )
    p_decode.add_argument("file")
    p_decode.add_argument(
        "-o", "--output", help="output file (default: write PPM to stdout)"
    )
    p_decode.set_defaults(func=_cmd_decode)

    p_check = sub.add_parser("check", help="validate structure and CRCs")
    p_check.add_argument("file")
    p_check.set_defaults(func=_cmd_check)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
