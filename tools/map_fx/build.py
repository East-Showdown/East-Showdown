"""Bake East Showdown map textures and grid-powered city lights with Pillow and NumPy."""
from pathlib import Path
import re
import struct

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "map"
TEXTURES = MAP / "terrain"
LIGHTS = ROOT / "gfx/models/buildings/es_city_lights"


def borders():
    # Preserve the three DX10 B8G8R8A8_UNORM_SRGB sizes consumed by HOI4.
    for i, profile in enumerate(((16, 88, 152), (45, 150), (130,))):
        w, h = 64 >> i, 32 >> i
        path = TEXTURES / f"border_province_{i}.dds"
        header = path.read_bytes()[:148]
        assert header[:4] == b"DDS " and header[84:88] == b"DX10"
        assert struct.unpack_from("<II", header, 12) == (h, w)
        assert struct.unpack_from("<I", header, 128)[0] == 91
        pixels = np.full((h, w, 4), (49, 43, 38, 0), np.uint8)
        m = h // 2
        pixels[m-len(profile):m+len(profile), :, 3] = np.array(profile + profile[::-1])[:, None]
        path.write_bytes(header + pixels.tobytes())


def water(height):
    # Heights below sea level are almost uniform. Combine narrow banks with the
    # broader shelf around peninsulas and islands. Keep the vanilla DDS sizes.
    land = Image.fromarray(np.uint8(height >= 96) * 255)
    coast = sum(np.asarray(land.filter(ImageFilter.GaussianBlur(radius)), np.float32) * (weight / 255)
                for radius, weight in ((4, .66), (21, .64), (80, .36)))
    shallow = np.clip(coast, 0, 1)
    colours = np.array([18, 42, 62], np.float32) + shallow[:, :, None] * np.array([39, 51, 35], np.float32)
    # Above sea level the river shader samples this same texture.
    colours[height >= 96] = [40, 73, 83]
    base = Image.fromarray(colours.round().astype(np.uint8))
    for i in range(3):
        out = base.resize((2816 >> i, 1024 >> i), Image.Resampling.LANCZOS)
        out.save(TEXTURES / f"colormap_water_{i}.dds", pixel_format="DXT1")


def prop(name, kind, values):
    header = b"!" + bytes([len(name)]) + name.encode() + kind.encode()
    if kind == "s":
        return header + struct.pack("<II", 1, len(values)+1) + values.encode() + b"\0"
    a = np.asarray(values, dtype="<"+kind).ravel()
    return header + struct.pack("<I", len(a)) + a.tobytes()


def light_plane():
    mesh = b"@@b@" + prop("pdxasset", "i", [1, 0]) + b"[object\0[[es_lightsShape\0[[[mesh\0"
    for key, data in (
        ("p", [(-1, 0, -1), (-1, 0, 1), (1, 0, 1), (1, 0, -1)]),
        ("n", [(0, 1, 0)] * 4), ("ta", [(1, 0, 0, 1)] * 4),
        ("u0", [(0, 0), (0, 1), (1, 1), (1, 0)]),
        ("tri", [0, 1, 2, 0, 2, 3]), ("boundingsphere", [0, 0, 0, 1.415]),
    ):
        mesh += prop(key, "i" if key == "tri" else "f", data)
    mesh += b"[[[[aabb\0" + prop("min", "f", [-1, -.01, -1]) + prop("max", "f", [1, .01, 1])
    mesh += b"[[[[material\0" + prop("shader", "s", "PdxMeshAdvanced")
    for key, filename in (("diff", "es_lights"), ("n", "es_windows"), ("spec", "es_windows")):
        mesh += prop(key, "s", filename + ".dds")
    (LIGHTS / "es_lights.mesh").write_bytes(mesh + b"[locator\0")


def city_sites(height):
    # Use the largest VP of each major city. Pick a real urban pixel close to
    # its centre, even if the centroid of the province falls in a river.
    lookup = np.zeros(1 << 24, np.uint16)
    for row in (MAP / "definition.csv").read_text(encoding="utf-8-sig").splitlines():
        if not row or not row[0].isdigit():
            continue
        pid, r, g, b = map(int, row.split(";")[:4])
        lookup[r * 65536 + g * 256 + b] = pid
    rgb = np.asarray(Image.open(MAP / "provinces.bmp"), np.uint32)
    provinces = lookup[(rgb[:, :, 0] << 16) + (rgb[:, :, 1] << 8) + rgb[:, :, 2]]
    urban = np.isin(np.asarray(Image.open(MAP / "terrain.bmp")), [13, 23]) & (height >= 96)
    candidates = []
    for file in sorted((ROOT / "history/states").glob("*.txt")):
        s = re.sub(r"#.*", "", file.read_text(encoding="utf-8-sig"))
        score, vp = max(((int(b), int(a)) for a, b in re.findall(
            r"victory_points\s*=\s*\{\s*(\d+)\s+(\d+)", s)), default=(0, 0))
        if score < 25:
            continue
        sid = int(re.search(r"\bid\s*=\s*(\d+)", s)[1])
        ids = list(map(int, re.search(r"\bprovinces\s*=\s*\{([^}]+)", s)[1].split()))
        y, x = np.nonzero(provinces == vp)
        assert vp in ids and x.size, file
        mask = np.isin(provinces, ids) & urban
        yy, xx = np.nonzero(mask)
        if not xx.size:
            continue
        dist = (xx - x.mean())**2 + (yy - y.mean())**2
        k = np.argmin(dist)
        if dist[k] > 18**2:
            continue
        candidates.append((score, sid, int(xx[k]), int(yy[k]), ids))
    # Use non-overlapping footprints so one city's power never lights another.
    sites = []
    light = np.zeros_like(height)
    for score, sid, x, y, ids in sorted(candidates, reverse=True):
        radius = min(42, round(2.8 * score**.5 + 4), x, y, height.shape[1]-x-1, height.shape[0]-y-1)
        for _, cx, cy, r in sites:
            radius = min(radius, max(abs(x-cx), abs(y-cy)) - r - 2)
        if radius < 5:
            continue
        area = np.s_[y-radius:y+radius+1, x-radius:x+radius+1]
        city = np.isin(provinces[area], ids) & urban[area]
        if city.sum() < 24:
            continue
        light[area] = city * 255
        sites.append((sid, x, y, radius))
    return sorted(sites), light


def lights(height):
    LIGHTS.mkdir(exist_ok=True, parents=True)
    light_plane()
    sites, mask = city_sites(height)
    city = Image.fromarray(mask)
    core = city.filter(ImageFilter.GaussianBlur(1.0))
    glow = city.filter(ImageFilter.GaussianBlur(3.5))
    Image.merge("RGB", (core, glow, city)).resize((2304, 1408), Image.Resampling.BOX).save(
        LIGHTS / "es_lights.dds", pixel_format="DXT1")
    pattern = Image.open(TEXTURES / "citylights_rgb_snowmask_a_0.dds").convert("RGB")
    pattern.resize((256, 256), Image.Resampling.LANCZOS).save(LIGHTS / "es_windows.dds", pixel_format="DXT1")
    header = "# Generated by tools/map_fx/build.py\n"
    effects = [header, "es_place_city_lights = {"]
    triggers = [header]
    for sid, x, y, r in sites:
        trigger = f"es_city_power_{sid}"
        triggers.append(f"{trigger} = {{ {sid} = {{ NOT = {{ check_variable = {{ energy_blackout_status > 0 }} }} }} }}")
        effects.append(f"\tcreate_entity = {{ entity = es_city_lights_entity id = {572000+sid} "
                       f"x = {x} y = {height.shape[0]-1-y} z = 0.18 scale = {r} min_zoom = 900 visible = {trigger} }}")
    effects.append("}")
    for folder, lines in (("scripted_effects", effects), ("scripted_triggers", triggers)):
        (ROOT / "common" / folder / "ES_city_lights.txt").write_text(
            "\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(sites), "city centres", [s for s in sites if s[0] in (94, 103)])


if __name__ == "__main__":
    h = np.asarray(Image.open(MAP / "heightmap.bmp"))
    borders()
    water(h)
    lights(h)
