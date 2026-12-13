"""Freeze comparable East Showdown builds and run independent January campaigns.

Keeps the player's checkout and normal HOI4 profile out of the game loop.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
from uuid import uuid4

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
REPO = LAB.parents[1]
sys.path.insert(0, str(LAB))
from experiments.prepare_probe import prepare
from series import check_bookmark, check_loaded_mods, queue_lock

BOOKMARK = "common/bookmarks/EAST_SHOWDOWN_2022_01_01.txt"
PRESETS = ("normal", "fast", "monthly", "sparse", "forward", "lite", "lite_monthly")
LITE_SETTINGS = """graphics={
    size={ x=1280 y=720 }
    min_gui={ x=1280 y=720 }
    fullScreen=no
    borderless=no
    shadows=no
    disable_3d_model_viewer=yes
    multi_sampling=0
    maxanisotropy=0
    vsync=no
}
mapRenderingOptions={
    draw_trees=no
    draw_postfx=no
    draw_sky=no
    draw_bloom=no
    draw_hires_terrain=no
    draw_citysprawl=no
    draw_shadows=no
    draw_weather_effects=no
    draw_water_reflections=no
    draw_units=no
    draw_buildings=no
    high_gfx_shaders=no
    draw_map_full_res=no
    texture_quality=2
}
master_volume=0.000000
music_volume=0.000000
autosave_tocloud=no
"""
DIRS = "common events gfx history interface localisation map music portraits sound tutorial".split()
BASE_FILES = (
    "common/ai_areas/default.txt", "common/ai_strategy/default.txt", "common/ai_strategy/RUS.txt", "common/ai_strategy/UKR.txt",
    "common/ai_strategy/ES_assault_recruitment.txt", "common/ai_templates/ES_assault_recruitment.txt",
    "common/ai_strategy/WGN.txt", "common/ai_templates/RUS.txt", "common/ai_templates/UKR.txt",
    "common/on_actions/ES_ai_on_actions.txt", "common/on_actions/es_on_actions.txt",
    "common/decisions/RUS_decisions.txt", "common/decisions/WGN_conquest_missions_decisions.txt",
    "common/decisions/BZ_raid_decisions.txt", "common/scripted_effects/ES_bz_breakthrough_scripted_effects.txt",
    "common/scripted_effects/ES_AI_scripted_effects.txt",
    "common/defines/aI_front.lua", "common/defines/ES_defines.lua",
    "common/ai_strategy_plans/RUS_historical_strategy_plan.txt",
    "common/national_focus/DPR.txt", "common/national_focus/LPR.txt",
    "common/decisions/LPR_decisions.txt", "common/decisions/DPR_decisions.txt",
    "common/decisions/UKR_decisions.txt", "common/decisions/WGN_decisions.txt",
    "common/scripted_effects/ES_ensure_LPR_units_templates_scripted_effects.txt",
    "history/units/RUS_bars.txt",
    "common/ai_strategy/ES_ai_autoplan.txt", "common/scripted_effects/ES_ai_behavior_effects.txt",
    "common/scripted_effects/ES_ai_production_effects.txt", "common/scripted_triggers/ES_ai_triggers.txt",
    "common/scripted_effects/ammo_scripted_effects.txt",
)
SCRIPTS = {
    "ES_ai_bookmarks": ("ai_strategy", "scripted_triggers"),
    "ES_ai_losses": ("ai_strategy", "scripted_effects"),
    "ES_adaptive_ai": ("ai_strategy", "on_actions", "scripted_effects", "scripted_triggers"),
    "ES_ai_border": ("ai_strategy", "scripted_effects", "scripted_triggers"),
    "ES_ai_industry": ("ai_strategy", "scripted_effects"),
    "ES_ai_plans": ("ai_strategy", "scripted_effects"),
    "ES_ai_wgn": ("scripted_effects", "scripted_triggers"),
    "ES_training_ai": ("ai_strategy", "on_actions"),
    "ES_ai_recruitment": ("ai_strategy", "ai_templates", "dynamic_modifiers", "on_actions", "scripted_effects", "ideas"),
    "ES_ai_training_models": ("scripted_effects",),
    "zz_ES_recruitment": ("synchronized_dynamic_tokens",),
}
ADDED = tuple(f"common/{d}/{filename}.txt" for filename, dirs in SCRIPTS.items() for d in dirs)
AI = BASE_FILES + ADDED


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def name(value):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,40}", value):
        raise argparse.ArgumentTypeError("Use a short alphanumeric identifier")
    return value


def reserve_counters(tag):
    """Observe the weekly inputs and flags in the disposable profile without advancing recruitment."""
    if tag not in ("RUS", "UKR"):
        raise ValueError(tag)
    return f'''    on_weekly_{tag} = {{
        effect = {{
            set_temp_variable = {{ lab_short = num_target_equipment_in_armies@infantry_equipment }}
            subtract_from_temp_variable = {{ lab_short = num_equipment_in_armies@infantry_equipment }}
            clamp_temp_variable = {{ var = lab_short min = 0 }}
            set_temp_variable = {{ lab_spare = num_equipment@infantry_equipment }}
            subtract_from_temp_variable = {{ lab_spare = lab_short }}
            set_temp_variable = {{ lab_short = num_target_equipment_in_armies@support_equipment }}
            subtract_from_temp_variable = {{ lab_short = num_equipment_in_armies@support_equipment }}
            clamp_temp_variable = {{ var = lab_short min = 0 }}
            set_temp_variable = {{ lab_support = num_equipment@support_equipment }}
            subtract_from_temp_variable = {{ lab_support = lab_short }}
            set_temp_variable = {{ lab_watch = 0 }}
            set_temp_variable = {{ lab_ready = 0 }}
            set_temp_variable = {{ lab_brake = 0 }}
            if = {{ limit = {{ has_country_flag = es_ai_training_watch }} set_temp_variable = {{ lab_watch = 1 }} }}
            if = {{ limit = {{ has_country_flag = es_ai_training_ready }} set_temp_variable = {{ lab_ready = 1 }} }}
            if = {{ limit = {{ has_country_flag = es_ai_local_brake }} set_temp_variable = {{ lab_brake = 1 }} }}
            log = "ES-TRAIN {tag} audit=1 wanted=[?ai_wants_divisions] divs=[?num_divisions] mp=[?manpower_k] spare=[?lab_spare] support=[?lab_support] phase=[?es_ai_phase] brake=[?lab_brake] watch=[?lab_watch] ready=[?lab_ready]"
        }}
    }}'''


def freeze(root, version, base):
    snapshots = root / "builds"
    dest = snapshots / version
    dest.mkdir(parents=True, exist_ok=True)
    if any(p.is_file() for p in dest.rglob("*")):
        raise FileExistsError(dest)
    initial = version == "v1"
    if initial:
        source = REPO
        cached = {}
    else:
        source = snapshots / "v1"
        cached = json.loads((snapshots / "v1.json").read_text(encoding="utf-8"))["files"]
    revision = None
    selected = set(AI)
    if version == "old":
        revision = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", base + "^{commit}"],
                                           cwd=REPO, text=True).strip()
        # A recent baseline may already contain some or all optional AI modules.
        # Omitting them would compare the new policy to an unrelated older AI.
        tracked = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", revision, "--", *AI],
                                          cwd=REPO, text=True)
        selected.intersection_update(tracked.splitlines())
        missing = set(BASE_FILES) - selected
        if missing:
            raise ValueError(f"Missing baseline scripts: {sorted(missing)}")
    files = {}
    for folder in [source / d for d in DIRS] + [source / "descriptor.mod"]:
        items = folder.rglob("*") if folder.is_dir() else (folder,)
        for path in items:
            if not path.is_file():
                continue
            rel = path.relative_to(source).as_posix()
            out = dest / rel
            if revision and rel in AI and rel not in selected:
                continue
            out.parent.mkdir(exist_ok=True, parents=True)
            if rel in AI and revision:
                out.write_bytes(subprocess.check_output(["git", "show", f"{revision}:{rel}"], cwd=REPO))
            elif initial or rel in AI:
                shutil.copyfile(REPO / rel, out)
            else:
                # Only immutable files in the private snapshots share storage.
                try:
                    os.link(path, out)
                except PermissionError:
                    shutil.copyfile(path, out)
                files[rel] = cached[rel]
                continue
            files[rel] = sha(out)
    # A frozen baseline can predate one of the scripts under test.
    for rel in sorted(selected - files.keys()):
        out = dest / rel
        out.parent.mkdir(exist_ok=True, parents=True)
        if revision:
            out.write_bytes(subprocess.check_output(["git", "show", f"{revision}:{rel}"], cwd=REPO))
        else:
            shutil.copyfile(REPO / rel, out)
        files[rel] = sha(out)
    assert set(AI).intersection(files) == selected
    dump(snapshots / (version + ".json"), dict(version=version, revision=revision, files=files))
    print(version, len(files), "files frozen", flush=True)


def run(root, cfg, variant, run_id, end, resume=None, preset="normal", timeout=7200,
        *, overlay=None, bookmark=BOOKMARK):
    source = root / "builds" / variant
    manifest = source.with_suffix(".json")
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    for rel in AI:
        path = source / rel
        if (sha(path) if path.exists() else None) != stored["files"].get(rel):
            raise ValueError("Modified snapshot: " + rel)
    if shutil.disk_usage(root).free < 45 * 1024**3:
        raise OSError("Less than 45 GiB left on archive drive")
    result = root / run_id
    result.mkdir(exist_ok=False)
    profile = Path(os.environ["LOCALAPPDATA"]) / "Temp" / ("ESYear" + uuid4().hex)
    args = SimpleNamespace(profile=profile,mode="series",variant=variant,country="RUS",target="UKR",
        other=None, request_state=None, seed=resume, east=source, east_version="1.20.*",
        only_bookmark=source / bookmark, after="2035.1.1", declare_wars=False,front_control={},defines={})
    data = prepare(args)
    if overlay:
        # Keep the full mod snapshot immutable. The last loaded mod can shadow
        # individual files or supply a test fixture without editing a user's save.
        hashes = {}
        for rel, content in sorted(overlay.items()):
            path = Path(rel)
            if (path.is_absolute() or path.drive or ".." in path.parts or
                    path.parts[0] not in ("common", "events", "history") or
                    path.suffix not in (".txt", ".lua") or "bookmarks" in path.parts):
                raise ValueError(f"Invalid probe file: {rel}")
            target = profile / "mod/ai_lab_probe" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
            hashes[path.as_posix()] = sha(target)
            archived = result / "overlay" / path
            archived.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, archived)
        data["overlay"] = hashes
    if preset == "lite_monthly" or (preset == "forward" and resume is not None):
        # Read existing daily country counters in both branches, without adding
        # orders, changing scopes in the main mod or overriding game rules.
        telemetry=profile/"mod/ai_lab_probe/common/on_actions/zz_annual_counters.txt"
        signals=["on_actions = {"]
        for tag in ("RUS","UKR"):
            signals.append(f'''    on_daily_{tag} = {{
        effect = {{
            log = "ES-OBS {tag} off=[?ammunition_divisions_off] def=[?ammunition_divisions_def] all=[?ammunition_divisions] phase=[?es_ai_phase] divs=[?num_divisions] loss=[?casualties_k] mp=[?manpower_k] queue=[?amount_manpower_in_deployment_queue]"
        }}
    }}''')
            if preset == "lite_monthly":
                signals.append(reserve_counters(tag))
        telemetry.write_text("\n".join(signals+["}",""]),encoding="utf8")
        data["counters_sha256"]=sha(telemetry)
        shutil.copyfile(telemetry, result / "counters.txt")
    # The command-line speed index is zero-based. 5 wraps to 0 in 1.20.2.
    if preset in ("lite", "lite_monthly"):
        with (profile / "settings.txt").open("x", encoding="utf-8") as f:
            f.write(LITE_SETTINGS)
        data["graphics_sha256"] = sha(profile / "settings.txt")
    data.update(profile=str(profile), snapshot=sha(manifest), end=end, speed=4, preset=preset,
                bookmark=bookmark, variant=variant)
    dump(result/"settings.json", data)
    print("Starting", run_id, variant, result, flush=True)
    archive = result / "saves"
    shell = shutil.which("pwsh") or "powershell.exe"
    command = [shell, "-NoProfile", "-File", str(HERE/"run_probe.ps1"), "-GameDirectory", cfg["game"],
               "-WorkingDirectory",cfg["working_directory"],"-Profile",str(profile),
               "-ArchiveDirectory",str(archive),"-TimeoutSeconds",str(timeout),"-CaptureDay",end]
    if preset in ("fast","sparse","forward"):
        command += ["-DisplayHelperPython",sys.executable]
    if preset=="forward":
        command += ["-FastForward"]
    if preset in ("sparse","monthly","lite_monthly"):
        command += ["-AutosaveInterval","MONTHLY"]
    with (result / "runner.log").open("w",encoding="utf-8") as log:
        proc = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
    receipt = profile / "probe-result.json"
    if receipt.exists():
        shutil.copyfile(receipt, result/"receipt.json")
    for f in ("system.log", "game.log", "error.log", "setup.log"):
        if (profile / "logs" / f).exists():
            shutil.copyfile(profile / "logs" / f, result / f)
    proc.check_returncode()
    check_loaded_mods(profile)
    if not resume:
        check_bookmark(profile, ".".join(str(int(n)) for n in Path(bookmark).stem.split("_")[-3:]))
    r = json.loads(receipt.read_text(encoding="utf-8-sig"))
    assert r["isolated_system_log"] and r["status"] == "captured"
    assert r["observed_date"].rsplit(".",1)[0] == end
    assert sha(archive / (r["observed_date"] + ".hoi4")) == r["snapshot_sha256"]
    print("Captured", run_id, r["observed_date"], len(list(archive.glob("*.hoi4"))), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("--freeze",type=name,nargs="+")
    ap.add_argument("--base",default="dd6b771f9")
    ap.add_argument("--runs",nargs="+",help="VERSION:RUN_ID ...")
    ap.add_argument("--end",default="2023.1.1")
    ap.add_argument("--resume",type=Path,help="Start each variant with this same uncompressed January campaign save")
    ap.add_argument("--preset",choices=PRESETS,default="normal")
    args = ap.parse_args()
    root = args.root.resolve()
    cfg = json.loads((LAB / "series.json").read_text(encoding="utf-8"))
    for version in args.freeze or []:
        freeze(root, version, args.base)
    if args.runs:
        with queue_lock():
            for entry in args.runs:
                variant, run_id = map(name, entry.split(":"))
                run(root, cfg, variant, run_id, args.end, args.resume,args.preset)


if __name__ == "__main__":
    main()
