"""Check map unit sprites, designer choices and the Millennium Dawn asset bundle.

Run with Python 3.10+ from any directory. The default game path is the local
Steam installation. A different installation may be passed as the first argument.
"""
from pathlib import Path
import re
import struct
import sys

from model_script import parse, read, val, walk

ROOT = Path(__file__).resolve().parents[1]
GAME = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("G:/SteamLibrary/steamapps/common/Hearts of Iron IV")
FILES = ROOT / "gfx/entities"
BUNDLE = ROOT / "gfx/models/units/es_md"
DATABASE = ROOT / "gfx/interface/equipmentdesigner/graphic_db"
errors = set()


def definitions(paths, kind):
    result = {}
    for path in paths:
        for node in walk(parse(read(path)), kind):
            key = val(node, "name")
            if not key:
                continue
            if key in result and kind != "animation":
                errors.add(f"Duplicate {kind} {key} in {path}")
            result[key] = (node, path)
    return result


def check_entity(key, chain=()):
    if key in chain:
        errors.add("Cycle " + " -> ".join((*chain, key)))
        return
    if key not in entities:
        errors.add(f"Missing local entity {key} for {chain}")
        return
    node, path = entities[key]
    parent = val(node, "clone")
    mesh = val(node, "pdxmesh")
    if parent:
        check_entity(parent, (*chain, key))
    if not mesh and parent:
        return
    if mesh not in meshes:
        errors.add(f"Missing local mesh {mesh} for {key} in {path.name}")
        return
    file = ROOT / val(meshes[mesh][0], "file")
    if not file.is_file() or not file.is_relative_to(ROOT / "gfx/models/units"):
        errors.add(f"Expected a local unit mesh for {key}, got {file}")


def check_unit_textures():
    # HOI4 loads some textures lazily when a unit or its preview first appears.
    for path in (ROOT / "gfx/models/units").rglob("*.dds"):
        with path.open("rb") as handle:
            header = handle.read(20)
        if not header.startswith(b"DDS ") or len(header) < 20:
            continue
        height, width = struct.unpack_from("<II", header, 12)
        if max(width, height) > 2048:
            errors.add(f"Unit texture exceeds 2048 ({width} x {height}): {path.relative_to(ROOT)}")


def check_designer_lists():
    # Hidden dropdown rows protrude under the header if the panel is taller than its offset.
    designer = parse(read(ROOT / "interface/divisiondesignerview.gui"))
    for window in walk(designer, "expandedWindow"):
        for grid in walk(window, "gridBoxType"):
            key = val(grid, "name")
            if key not in {"divisions_grid", "names_grid", "equipment_categories_grid"}:
                continue
            y = int(val(val(window, "position"), "y"))
            height = int(val(val(window, "size"), "height"))
            if y + height > 0:
                errors.add(f"Closed {key} overlaps the designer header by {y + height}px")


def check_artillery_template():
    path = ROOT / "common/scripted_effects/ES_ensure_UKR_units_templates_scripted_effects.txt"
    effect = val(parse(read(path)), "ensure_unit_template_UKR_Artileriyskiy_divizion", [])
    templates = [t for t in walk(effect, "division_template") if val(t, "name") == "Artileriyskiy batalion"]
    if len(templates) != 1:
        errors.add("Expected one Ukrainian towed artillery template")
        return
    override = val(templates[0], "override_model")
    if override:
        check_entity(override)
        if override != "UKR_es_d30_entity":
            errors.add(f"Unexpected Ukrainian towed artillery override: {override}")


def check_imports():
    animations = definitions((GAME / "gfx/models/units").rglob("*.asset"), "animation")
    animations.update(definitions((ROOT / "gfx/models/units").rglob("*.asset"), "animation"))
    textures = {p.name.lower(): p for p in BUNDLE.rglob("*.dds")}
    used = set()
    for key, (node, _) in meshes.items():
        if not key.startswith("es_md_"):
            continue
        path = ROOT / val(node, "file")
        if not path.is_file():
            errors.add(f"Missing {path}")
            continue
        used.add(path)
        names = {s.decode("ascii") for s in re.findall(rb"[\w./ -]+\.dds", path.read_bytes(), re.I)}
        for settings in walk(node, "meshsettings"):
            names.update(v for k, v in settings if k.startswith("texture_"))
        for name in names:
            texture = textures.get(name.lower())
            if not texture:
                errors.add(f"{key} needs texture {name}")
            else:
                used.add(texture)
        for anim in walk(node, "animation"):
            name = val(anim, "type")
            if name not in animations:
                errors.add(f"{key} needs animation {name}")
                continue
            data, source = animations[name]
            file = source.parent / val(data, "file")
            if not file.is_file() and file.is_relative_to(ROOT):
                file = GAME / file.relative_to(ROOT)
            if not file.is_file():
                errors.add(f"Missing {file} for {key}")
            used.add(file)
    for path in BUNDLE.rglob("*"):
        if path.is_file() and path.suffix in {".mesh", ".dds", ".anim"} and path not in used:
            errors.add(f"Unused file {path}")


if not (GAME / "gfx/models/units").is_dir():
    sys.exit("Pass the path to the Hearts of Iron IV installation.")
entities = definitions(FILES.glob("*.asset"), "entity")
meshes = definitions(FILES.glob("*.gfx"), "pdxmesh")
for name, (node, path) in entities.items():
    if path.stem not in {"z_es_modern", "zz_es_modern_units", "zz_es_modern_dlc"}:
        continue
    check_entity(name)
    for attachment in walk(node, "attach"):
        for socket, target in attachment:
            if socket != "name" and isinstance(target, str):
                check_entity(target, (name,))

tags = {k for p in (ROOT / "common/country_tags").glob("*.txt") for k, _ in parse(read(p))}
units = 0
sprites = 0
for folder, group in [("common/units", "sub_units"), ("common/units/equipment", "equipments")]:
    for path in (ROOT / folder).glob("*.txt"):
        for block in walk(parse(read(path)), group):
            for name, data in block:
                if not isinstance(data, list):
                    continue
                sprite = val(data, "sprite")
                if group == "sub_units":
                    units += 1
                    if not sprite:
                        errors.add(f"Missing unit sprite for {name}")
                # Trains and convoys use separate map systems.
                if not sprite or sprite in {"train", "convoy"}:
                    continue
                sprites += 1
                check_entity(sprite + "_entity", (name,))
                for tag in tags:
                    override = f"{tag}_{sprite}_entity"
                    if override in entities:
                        check_entity(override, (name,))

for path in DATABASE.glob("*.txt"):
    for pool in walk(parse(read(path)), "models"):
        for name, _ in pool:
            check_entity(name, (path.name,))

for folder in ("common/scripted_effects", "common/decisions", "history/countries", "events"):
    for path in (ROOT / folder).glob("*.txt"):
        for name in re.findall(r'(?m)^\s*model\s*=\s*"?(\w+_entity)', read(path)):
            check_entity(name, (path.name,))

check_designer_lists()
check_unit_textures()
check_artillery_template()
check_imports()
if not units or not any(BUNDLE.rglob("*.mesh")):
    errors.add("No units or imported assets found")
if errors:
    sys.exit("\n".join(sorted(errors)))
print(f"OK: {units} unit types, {sprites} explicit sprites, {len(tags)} country tags.")
