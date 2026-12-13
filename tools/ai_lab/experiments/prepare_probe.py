"""Create an isolated HOI4 playtest profile for one controlled A/B arm."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil


PROBE = "ai_lab_probe"
COHESION_DEFINE = "MIN_FRONT_SIZE_TO_CONSIDER_STANDARD_COHESION"


def tag(value):
    if not re.fullmatch(r"[A-Z][A-Z0-9]{2}", value):
        raise argparse.ArgumentTypeError("A country tag must have three characters, e.g. GER")
    return value


def day(value):
    if not re.fullmatch(r"[0-9]{1,4}\.(0?[1-9]|1[0-2])\.(0?[1-9]|[12][0-9]|3[01])", value):
        raise argparse.ArgumentTypeError("Use an in-game date such as 1936.1.3")
    return value


def write(root, relpath, value):
    path = root / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def controls(mode, variant, target, other, request_state):
    execute = "yes" if mode == "orders" and variant == "B" else "no"
    poke = "yes" if mode == "manual" and variant == "B" else "no"
    def control_for(enemy, execute_order, manual_attack):
        return f"""    ai_strategy = {{
        type = front_control
        ordertype = front
        tag = {enemy}
        priority = 10000
        execute_order = {execute_order}
        manual_attack = {manual_attack}
    }}\n"""

    result = control_for(target, execute, poke)
    if other is not None:
        result += control_for(other, "no", "no")
    if mode == "request":
        value = 100 if variant == "B" else 0
        match = f"state = {request_state}" if request_state is not None else f"tag = {target}"
        result += f"    ai_strategy = {{ type = front_unit_request {match} value = {value} }}\n"
    elif mode == "priority":
        # Rules disagree in both arms. Change only the priority of the yes rule.
        priority = 10001 if variant == "B" else 9999
        result += f"""    ai_strategy = {{
        type = front_control
        ordertype = front
        tag = {target}
        priority = {priority}
        execute_order = yes
        manual_attack = no
    }}\n"""
    return result


def war_conditions(args, indent):
    enemies = [args.target] if args.other is None else [args.target, args.other]
    return "\n".join(f"{indent}has_war_with = {enemy}" for enemy in enemies)


def strategy(args):
    return f"""{PROBE}_{args.mode} = {{
    allowed = {{ original_tag = {args.country} }}
    enable = {{
        date > {args.after}
{war_conditions(args, '        ')}
    }}
    abort_when_not_enabled = yes
{controls(args.mode, args.variant, args.target, args.other, args.request_state)}}}
"""


def actions(args):
    wars = ""
    if args.declare_wars:
        enemies = [args.target] if args.other is None else [args.target, args.other]
        declarations = "".join(f"""                if = {{
                    limit = {{ NOT = {{ has_war_with = {enemy} }} }}
                    declare_war_on = {{ target = {enemy} type = annex_everything }}
                }}\n""" for enemy in enemies)
        wars = f"""            if = {{
                limit = {{
                    date > {args.after}
                    NOT = {{ has_country_flag = ai_lab_wars_started }}
                }}
                set_country_flag = ai_lab_wars_started
{declarations}            }}
"""
    tags = "/".join(filter(None, (args.country, args.target, args.other)))
    return f"""on_actions = {{
    on_daily_{args.country} = {{
        effect = {{
{wars}            if = {{
                limit = {{
                    date > {args.after}
{war_conditions(args, '                    ')}
                }}
                log = "AI-LAB {args.mode} {args.variant} {tags} eligible"
            }}
        }}
    }}
}}
"""


def seed_digest(path):
    if path is None:
        return None
    with path.open("rb") as file:
        if file.read(5) != b"HOI4t":
            raise ValueError("Expected a text-format HOI4 save (HOI4t)")
        file.seek(0)
        return hashlib.file_digest(file, "sha256").hexdigest()


def prepare(args):
    if len({args.country, args.target, args.other}) != 3:
        raise ValueError("The owner and both opposition tags must be different")
    if args.other is None and args.mode == "request" and args.request_state is None:
        raise ValueError("The allocation probe needs a second opposition tag or a state filter")
    if args.request_state is not None and (args.request_state < 1 or args.mode != "request"):
        raise ValueError("--request-state is a positive state ID and only applies in request mode")
    digest = seed_digest(args.seed)
    east_descriptor = None
    if args.east is not None:
        east = args.east.resolve(strict=True)
        east_descriptor = (east / "descriptor.mod").read_text(encoding="utf-8-sig")
        east_descriptor = re.sub(r"(?m)^\s*path\s*=\s*.*$", "", east_descriptor)
        if args.east_version:
            east_descriptor = re.sub(r"(?m)^\s*supported_version\s*=\s*.*$", "", east_descriptor)
            east_descriptor += f'\nsupported_version="{args.east_version}"\n'
        east_descriptor += f'\npath="{east.as_posix()}"\n'
    elif args.east_version:
        raise ValueError("--east-version needs --east")
    bookmark = args.only_bookmark.read_bytes() if args.only_bookmark else None

    profile = args.profile.absolute()
    profile.mkdir(parents=True, exist_ok=False)
    enabled = []
    if east_descriptor is not None:
        write(profile, "mod/ai_lab_east.mod", east_descriptor)
        enabled.append("mod/ai_lab_east.mod")
    mod = profile / "mod" / PROBE
    descriptor = 'name="AI Lab Probe"\nsupported_version="1.20.*"\n'
    if bookmark is not None:
        descriptor += 'replace_path="common/bookmarks"\n'
    write(mod, "descriptor.mod", descriptor)
    write(profile, f"mod/{PROBE}.mod", descriptor + f'path="mod/{PROBE}"\n')
    enabled.append(f"mod/{PROBE}.mod")
    write(profile, "dlc_load.json", json.dumps({"disabled_dlcs": [], "enabled_mods": enabled}))
    if args.mode != "series":
        write(mod, "common/ai_strategy/zz_ai_lab_probe.txt", strategy(args))
    elif args.front_control:
        settings = "\n".join(f"        {key} = {value}" for key, value in args.front_control.items())
        write(mod, "common/ai_strategy/zz_ai_lab_probe.txt", f"""{PROBE}_series = {{
    allowed = {{ original_tag = {args.country} }}
    enable = {{ date > {args.after} has_war_with = {args.target} }}
    abort_when_not_enabled = yes
    ai_strategy = {{
        type = front_control
        ordertype = front
        tag = {args.target}
{settings}
    }}
}}
""")
    write(mod, "common/on_actions/zz_ai_lab_probe.txt", actions(args))
    defines = {}
    if args.mode == "series":
        defines = args.defines
        if defines:
            lines = []
            for key, value in sorted(defines.items()):
                if key == "NMilitary.PLAN_COHESION_WEIGHTS":
                    value = "{ " + ", ".join(map(str, value)) + " }"
                lines.append(f"NDefines.{key} = {value}\n")
            write(mod, "common/defines/zzzz_ai_lab_probe.lua", "".join(lines))
    if args.mode == "cohesion":
        defines[COHESION_DEFINE] = 2000 if args.variant == "A" else 20
        write(mod, "common/defines/zzzz_ai_lab_probe.lua",
              f"NDefines.NAI.{COHESION_DEFINE} = {defines[COHESION_DEFINE]}\n")
    if bookmark is not None:
        directory = mod / "common" / "bookmarks"
        directory.mkdir(parents=True, exist_ok=False)
        (directory / args.only_bookmark.name).write_bytes(bookmark)

    if args.seed is not None:
        save_dir = profile / "save games"
        save_dir.mkdir()
        shutil.copyfile(args.seed, save_dir / "ailab_seed.hoi4")
    manifest = {
        "mode": args.mode,
        "variant": args.variant,
        "country": args.country,
        "target": args.target,
        "other": args.other,
        "after": args.after,
        "declare_wars": args.declare_wars,
        "east_showdown": args.east is not None,
        "east_version_override": args.east_version,
        "bookmark_sha256": hashlib.sha256(bookmark).hexdigest() if bookmark is not None else None,
        "request_state": args.request_state,
        "seed_sha256": digest,
    }
    if defines:
        manifest["defines"] = defines
    if args.mode == "series":
        manifest["front_control"] = args.front_control
    write(profile, "ai-lab-probe.json", json.dumps(manifest, indent=2) + "\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path, help="New directory for the test profile")
    parser.add_argument("mode", choices=("orders", "manual", "priority", "request", "cohesion"))
    parser.add_argument("variant", choices=("A", "B"))
    parser.add_argument("--country", type=tag, default="GER")
    parser.add_argument("--target", type=tag, default="POL")
    parser.add_argument("--other", type=tag, default="CZE")
    parser.add_argument("--single-front", action="store_true", help="Only require war against --target")
    parser.add_argument("--request-state", type=int, help="Match front_unit_request by state instead of tag")
    parser.add_argument("--after", type=day, default="1936.1.3")
    parser.add_argument("--seed", type=Path, help="Identical text-format source save for both arms")
    parser.add_argument("--declare-wars", action="store_true", help="Declare both wars in the test world after the chosen date")
    parser.add_argument("--east", type=Path, help="East-Showdown checkout to mount before the test overlay")
    parser.add_argument("--east-version", choices=("1.20.*",), help="Declare this version in the isolated launcher descriptor")
    parser.add_argument("--only-bookmark", type=Path, help="Copy a bookmark unchanged and temporarily hide other start choices")
    args = parser.parse_args()
    if args.single_front:
        args.other = None
    try:
        print(json.dumps(prepare(args), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
