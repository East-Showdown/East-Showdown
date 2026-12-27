"""Pack existing battalion symbols for the single-frame division picker.

Run with --check to verify the asset pairs and the picker without writing files.
"""
from argparse import ArgumentParser
from pathlib import Path
import re
import struct

from model_script import parse, read, val, walk

ROOT = Path(__file__).resolve().parents[1]
# Numeric IDs belong to saved templates. Add new icons at the end.
UNITS = ("tank_sov", "ifv_sov", "apc", "towed_art", "MRLS", "sp_aa", "lancet", "spetsnaz")
COUNTERS = ROOT / "gfx/interface/counters"


def first_frame(path, width, height):
    """Copy BGRA rows without resampling or including the NATO frame."""
    raw = path.read_bytes()
    if raw[:4] != b"DDS " or struct.unpack_from("<II", raw, 12) != (height, 2 * width):
        raise ValueError(f"Expected a two-frame DDS strip: {path}")
    if raw[84:88] == b"DX10":
        if struct.unpack_from("<I", raw, 128)[0] not in (87, 91):
            raise ValueError(f"Expected DXGI BGRA8: {path}")
        offset = 148
    else:
        masks = (32, 0xff0000, 0xff00, 0xff, 0xff000000)
        if raw[84:88] != bytes(4) or struct.unpack_from("<5I", raw, 88) != masks:
            raise ValueError(f"Expected uncompressed BGRA8: {path}")
        offset = 128
    pitch = width * 4
    pixels = b"".join(raw[i:i + pitch] for i in range(offset, offset + 2 * pitch * height, 2 * pitch))
    if len(pixels) != pitch * height or not any(pixels[3::4]):
        raise ValueError(f"Incomplete or transparent symbol: {path}")
    # One uncompressed 2D surface, no mip levels.
    header = bytearray(128)
    struct.pack_into("<4s5I", header, 0, b"DDS ", 124, 0x100f, height, width, pitch)
    struct.pack_into("<9I", header, 76, 32, 0x41, 0, 32, 0xff0000, 0xff00, 0xff, 0xff000000, 0x1000)
    return bytes(header) + pixels


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sprites = {}
    for node in walk(parse(read(ROOT / "interface/subuniticons.gfx")), "spriteType"):
        key = val(node, "name")
        path = val(node, "textureFile") or val(node, "texturefile")
        if key.startswith("GFX_div_templ_") and key in sprites:
            raise ValueError(f"Duplicate template sprite {key}")
        sprites[key] = ROOT / path
    expected = set(range(len(UNITS)))
    for suffix, source, width, height in (("large", "medium", 76, 42), ("small", "medium_white", 30, 12)):
        ids = {int(m[1]) for k in sprites if (m := re.fullmatch(rf"GFX_div_templ_(\d+)_{suffix}", k))}
        if ids & set(range(72)) != expected or not set(range(72, 81)) <= ids:
            raise ValueError(f"Check the visible IDs and reserved badges ({suffix}): {sorted(ids)}")
        for number, unit in enumerate(UNITS):
            src = sprites[f"GFX_unit_{unit}_icon_{source}"]
            dst = sprites[f"GFX_div_templ_{number}_{suffix}"]
            if dst != COUNTERS / f"division_templates_{suffix}/custom_template_{number:03}.dds":
                raise ValueError(f"Unexpected destination {dst}")
            payload = first_frame(src, width, height)
            if args.check:
                if dst.read_bytes() != payload:
                    raise ValueError(f"Rebuild {dst} from {src}")
            else:
                dst.parent.mkdir(exist_ok=True)
                dst.write_bytes(payload)
        for n in range(72, 81):
            if not sprites[f"GFX_div_templ_{n}_{suffix}"].is_file():
                raise ValueError(f"Missing reserved badge {n} ({suffix})")
    print(f"OK: {len(UNITS)} division symbols with map counterparts, badges 72-80 reserved.")


if __name__ == "__main__":
    main()
