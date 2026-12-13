"""Run scenario tests against a frozen East Showdown tree and archive the exact overlay."""
import argparse
import json
import re
from pathlib import Path

if __package__:
    from .annual import LAB, REPO, name, queue_lock, run, sha
else:
    from annual import LAB, REPO, name, queue_lock, run, sha

RULES = "common/game_rules/ES_game_rules.txt"
OPTIONS = ("OFF", "KIYEV", "KIYEVFULLBACK", "FULLBACK", "BORDER", "NOVOROS",
           "DONBASS", "DNEPRR", "DNEPRL")
STARTS = {"jan": "2022_01_01", "apr": "2022_04_15", "sep": "2022_09_06", "jun23": "2023_06_01"}


def rule_default(raw, option):
    """Change only the default choice inside the private copy of this rule."""
    if option not in OPTIONS:
        raise ValueError(option)
    text = raw.decode("utf-8")
    key = text.index("es_russian_operation_rule = {")
    stop = text.index("\n}", key)
    rule = text[key:stop]
    pattern = r'(default|option)(?=\s*=\s*\{\s*name\s*=\s*"ES_OPERATION_OF_SMO_([A-Z]+)")'
    choices = re.findall(pattern, rule)
    if sorted(n for _, n in choices) != sorted(OPTIONS) or ("default", "OFF") not in choices:
        raise ValueError("Unexpected operation choices")
    rule = re.sub(pattern, lambda m: "default" if m[2] == option else "option", rule)
    return (text[:key] + rule + text[stop:]).encode("utf-8")


def edits(source, folder, include):
    updates = {}
    if include:
        for directory in ("common", "events", "history"):
            for path in (REPO / directory).rglob("*"):
                if path.suffix not in (".txt", ".lua") or not path.is_file():
                    continue
                rel = path.relative_to(REPO).as_posix()
                if (not (source / rel).exists() or sha(path) != sha(source / rel)):
                    updates[rel] = path.read_bytes()
    if folder:
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in (".txt", ".lua"):
                updates[path.relative_to(folder).as_posix()] = path.read_bytes()
    return updates


def skip_queued(root, label):
    """Honor a one-shot request for a named pending test, never a running game."""
    token = root / "requests" / (name(label) + ".skip")
    if not token.is_file():
        return False
    if token.is_symlink() or token.resolve() != token or token.read_text(encoding="utf8").strip() != label:
        raise ValueError("Unexpected queue request")
    token.rename(token.with_suffix(".skipped"))
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("runs", nargs="+", help="unique_id[:operation option]")
    p.add_argument("--base", type=name, default="v1")
    p.add_argument("--working", action="store_true", help="include new and changed mod scripts")
    p.add_argument("--extra", type=Path, help="directory with additional probe files")
    p.add_argument("--end", required=True)
    p.add_argument("--start", choices=STARTS, default="jan")
    p.add_argument("--preset", choices=("normal", "fast", "monthly", "sparse", "forward"), default="normal")
    p.add_argument("--resume", type=Path)
    a = p.parse_args()
    root = a.root.resolve()
    cfg = json.loads((LAB / "series.json").read_text(encoding="utf-8"))
    source = root / "builds" / a.base
    if not source.is_dir() or (a.extra and not a.extra.is_dir()):
        p.error("Missing base build or extra files")
    overlay = edits(source, a.extra, a.working)
    bookmark = f"common/bookmarks/EAST_SHOWDOWN_{STARTS[a.start]}.txt"
    with queue_lock():
        for entry in a.runs:
            label, _, option = entry.partition(":")
            if skip_queued(root, label):
                print("Skipped pending test", label, flush=True)
                continue
            changes = overlay.copy()
            if option:
                if a.resume:
                    p.error("A save already contains the game rules")
                changes[RULES] = rule_default(changes.get(RULES, (source / RULES).read_bytes()), option)
            run(root, cfg, a.base, name(label), a.end, a.resume, a.preset, overlay=changes, bookmark=bookmark)


if __name__ == "__main__":
    main()
