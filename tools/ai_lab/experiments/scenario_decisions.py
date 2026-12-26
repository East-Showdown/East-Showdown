"""Formation decisions in HOI4 saves. Never count random_item as a selection."""
import argparse
from collections import Counter, defaultdict
from datetime import date, timedelta
import json
from pathlib import Path
import re

if __package__:
    from .annual_metrics import section, saves, stamp, payload
    from .scenario_audit import verify, write_csv
    from .scenario_metrics import data as unit_data
else:
    from annual_metrics import section, saves, stamp, payload
    from scenario_audit import verify, write_csv
    from scenario_metrics import data as unit_data

SIDES = ("RUS", "WGN", "DPR", "LPR", "UKR")
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|#[^\r\n]*|[{}]')
HEADER = re.compile(r"([A-Za-z0-9_.'@:-]+)\s*=\s*$")
CALL = re.compile(r"\b([A-Za-z0-9_']+)\s*=\s*yes\b")
COHORT = re.compile(r'(?m)^\s*id\s*=\s*(\d{6,10})\s*$')
RAW_ID = re.compile(rb"\n\t{4}id=\{ id=(\d+) type=(\d+) \}")
SCRIPT_ID = re.compile(rb"\n\t{4}script_id=(\d+)")
NAME = re.compile(rb'\n\t{5}override="((?:\\.|[^"\\])*)"')
FIXED_NAME = re.compile(r'\bname\s*=\s*(?:"((?:\\.|[^"\\\n])*)"|\\"([^\n]*?)\\")')


def clean(body):
    return TOKEN.sub(lambda m: " " * len(m[0]) if m[0][0] == "#" else m[0], body)


def blocks(text):
    """Yield immediate children including offsets. Quotes and comments can contain braces."""
    depth = 0
    for match in TOKEN.finditer(text):
        if match[0] == "{":
            if not depth:
                lhs = HEADER.search(text[max(0, match.start() - 180):match.start()])
                start, name = match.start(), (lhs[1] if lhs else "")
            depth += 1
        elif match[0] == "}":
            depth -= 1
            if depth == 0 and name:
                yield name, start, match.start(), text[start+1:match.start()]
            if depth < 0:
                raise ValueError("Unexpected closing brace")
    if depth:
        raise ValueError("Incomplete decision block")


def read(path):
    return clean(path.read_text(encoding="utf-8-sig", errors="replace"))


def catalog(mod, overlay=None):
    effects = {}
    for path in (mod / "common/scripted_effects").glob("*.txt"):
        for name, _, _, body in blocks(read(path)):
            effects[name] = body
    cache = {}

    def sources(text):
        values = [text]
        pending = set(CALL.findall(text)).intersection(effects)
        done = set()
        while pending:
            k = pending.pop()
            if k in done:
                continue
            done.add(k)
            part = effects[k]
            values.append(part)
            pending.update(set(CALL.findall(part)).intersection(effects) - done)
        return "\n".join(values)

    # A decision can be selected explicitly by a focus. Keep evidence of that
    # path separate even when the decision has a nonzero AI weight as well.
    forced = defaultdict(set)
    for where in ("common/national_focus", "common/on_actions", "common/scripted_effects", "events", "common/decisions"):
        for path in (mod / where).glob("*.txt"):
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
            if "activate_decision" not in raw:
                continue
            for name in re.findall(r"\bactivate_decision\s*=\s*([A-Za-z0-9_]+)", clean(raw)):
                forced[name].add(path.relative_to(mod).as_posix())
    result = {}
    for tag in SIDES:
        for path in (mod / "common/decisions").glob(tag + "*.txt"):
            override = overlay / path.relative_to(mod) if overlay else None
            raw = read(override if override and override.is_file() else path)
            for category, offset, _, group in blocks(raw):
                for name, start, _, body in blocks(group):
                    if not re.match(r"(?i)" + tag + "_", name):
                        continue
                    entries = {k: b for k, _, _, b in blocks(body)}
                    reward = "\n".join(entries.get(effect, "") for effect in
                                       ("complete_effect", "remove_effect", "timeout_effect"))
                    expanded = sources(reward)
                    oobs = sorted(set(re.findall(r'\bload_oob\s*=\s*"?([\w.-]+)', expanded)))
                    if not oobs and not re.search(r"\bcreate_unit\s*=", expanded):
                        continue
                    definitions = [expanded]
                    for key in oobs:
                        if key not in cache:
                            source = mod / "history/units" / (key if key.endswith(".txt") else key + ".txt")
                            cache[key] = read(source) if source.is_file() else ""
                        definitions.append(cache[key])
                    joined = "\n".join(definitions)
                    ids = {int(x) for x in COHORT.findall(joined)}
                    names = {(a or b).strip() for a, b in FIXED_NAME.findall(joined) if len(a or b) >= 5}
                    focus = sorted(set(re.findall(r"\bhas_completed_focus\s*=\s*(\w+)", entries.get("visible", "") + entries.get("available", ""))))
                    ai = entries.get("ai_will_do", "")
                    weight = re.search(r"\b(?:factor|base)\s*=\s*(-?[\d.]+)", ai)
                    timer = re.search(r"\bdays_remove\s*=\s*(\d+)", body)
                    if name in result:
                        raise ValueError(f"Duplicate decision {name}")
                    result[name] = dict(tag=tag, decision=name, category=category,
                                        source=path.relative_to(mod).as_posix(),
                                        line=1+raw.count("\n", 0, offset+start+1),
                                        mission=int(bool(re.search(r"\bdays_mission_timeout\s*=|\bselectable_mission\s*=", body))),
                                        forced_by=" ".join(sorted(forced[name])),
                                        days=int(timer[1]) if timer else 0,
                                        weight=weight[1] if weight else "",
                                        focuses=" ".join(focus), oob=" ".join(oobs), ids=ids,
                                        names=names, body=body)
    return result


def observer(mod, specs):
    """Log native effects and independent weekly condition checks only in a private probe."""
    result = {}
    files = defaultdict(set)
    by_tag = defaultdict(list)
    categories = {}
    for path in (mod / "common/decisions/categories").glob("*.txt"):
        for name, _, _, body in blocks(read(path)):
            categories[name] = " ".join(t for k, _, _, t in blocks(body) if k in ("allowed", "visible"))
    for name, spec in specs.items():
        files[spec["source"]].add(name)
        if spec["mission"] or spec["forced_by"]:
            continue
        checks = [categories[spec["category"]]]
        checks.extend(value for key, _, _, value in blocks(spec["body"])
                      if key in ("allowed", "visible", "available", "custom_cost_trigger"))
        # A snapshot is advisory. Timers and once-only status are audited from
        # the save, not inferred from these boolean expressions.
        price = re.search(r"(?m)^\s*cost\s*=\s*(\d+)", spec["body"])
        minimum = int(price[1]) if price else 0
        triggers = "\n".join(checks)
        if re.search(r"\b(?:FROM|PREV|random_list|random)\b|[@$]", triggers):
            raise ValueError(f"Cannot safely copy non-country trigger {name}")
        by_tag[spec["tag"]].append(
            "if = { limit = { " + triggers + " }\n"
            + f'log = "ES-FORM possible {name} cost={minimum} pp=[?political_power] cp=[?command_power] mp=[?manpower_k]" }}'
        )
    for rel, selection in files.items():
        raw = (mod / rel).read_bytes()
        plain = raw.decode("utf-8-sig")
        parsed = clean(plain)
        edits = []
        found = set()
        for _, offset, _, group in blocks(parsed):
            for name, child, _, body in blocks(group):
                if name not in selection:
                    continue
                found.add(name)
                start = offset + child + 2
                stages = {"complete_effect": "start", "remove_effect": "end",
                          "cancel_effect": "cancel", "timeout_effect": "timeout"}
                for key, n, _, _ in blocks(body):
                    if key in stages:
                        edits.append((start + n + 1, f'\nlog = "ES-FORM {stages[key]} {name}"\n'))
        if selection != found:
            raise ValueError(rel)
        for pos, insertion in sorted(edits, reverse=True):
            if plain[pos - 1] != "{":
                raise ValueError(f"Bad insertion at {rel}:{pos}")
            plain = plain[:pos] + insertion + plain[pos:]
        result[rel] = plain.encode("utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8")
    lines = ["on_actions = {"]
    for tag in SIDES:
        lines.append(f"on_weekly_{tag} = {{ effect = {{ if = {{ limit = {{ is_ai = yes }}")
        lines.extend(by_tag[tag])
        lines.append("} } }")
    result["common/on_actions/zz_es_formation_test.txt"] = ("\n".join(lines + ["}", ""])).encode("utf8")
    return result


def status(country):
    """HOI4 also writes RNG bookkeeping for rejected decisions. Omit that section."""
    out = defaultdict(set)
    entries = section(country, b"decision_status", 2)
    for element in re.split(rb"\n\t{3}(?!\t)", entries)[1:]:
        key, _, body = element.partition(b"={")
        if key == b"decisions_taken":
            for name in body.split():
                out[name.decode("ascii", errors="replace")].add("taken")
        elif key in (b"active_timed_decision", b"decision_to_remove", b"decision_to_re_enable"):
            name = re.search(rb'\bdecision="([^"]+)"', body)
            if name:
                state = re.search(rb"\bstate=(\w+)", body)
                out[name[1].decode("utf-8", errors="replace")].add((state[1] if state else key).decode())
    return out


def unit_keys(country):
    for entry in section(country, b"units", 2).split(b"\n\t\t\tdivision={")[1:]:
        body = entry.partition(b"\n\t\t\t}")[0]
        key = RAW_ID.search(body)
        if not key:
            continue
        sid = SCRIPT_ID.search(body)
        name = NAME.search(body)
        yield (int(key[1]), int(key[2])), int(sid[1]) if sid else 0, name[1].decode("utf8", "replace").strip() if name else ""


def wgn_outcomes(log):
    """The repeatable WGN decisions log their completion, not their start."""
    result = defaultdict(list)
    for line in log.splitlines():
        item = re.search(r"Decision (WGN_prisoner_recruitment_decision_[1-9])\b", line)
        if item:
            stamps = re.findall(r"\[(\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,2})\]", line)
            if stamps:
                y, m, d, h = stamp(stamps[-1])
                result[date(y, m, d) + timedelta(days=int(h >= 2))].append(item[1])
    return result


def wgn_template(raw):
    for tpl in section(raw, b"division_templates", 0).split(b"\n\tdivision_template={")[1:]:
        if b'name="Batalion Zekov CHVK Wagnera"' in tpl and b'country="WGN"' in tpl:
            match = re.search(rb"\n\t\tid=(\{ id=\d+ type=\d+ \})", tpl)
            if match:
                return match[1]
    return None


def unique_mobilization(candidates, day, actions):
    """Older builds used identical names and IDs for both Donbas decisions.
    Attribute a new engine ID in those archived runs only when one timer ended that day.
    """
    if candidates != {"DPR_mobilization_decision", "LPR_mobilization_decision"}:
        return None
    completed = [k for k in candidates if (day, "decision_to_re_enable") in actions.get(k, ())]
    return completed[0] if len(completed) == 1 else None


def inspect(root, label, mod=None):
    folder = root / label
    receipt, _ = verify(folder)
    if receipt["gaps"] or receipt.get("cadence") != "daily":
        raise ValueError("Continuous daily records are required to audit selections")
    cfg = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    data = catalog(mod or root / "builds" / cfg["variant"], folder / "overlay")
    first_seen, previous, latest = {}, {}, {}
    log = (folder / "game.log").read_text(encoding="utf-8-sig", errors="replace")
    wgn_dates = wgn_outcomes(log)
    ever = set()
    actions = defaultdict(list)
    introduced = defaultdict(list)
    shared = []
    sources = defaultdict(set)
    for name, spec in data.items():
        for key in spec["ids"] | spec["names"]:
            sources[key].add(name)
    baseline = None
    details = []
    for ts, path in saves(folder):
        raw, actual, _ = payload(path)
        if ts != actual:
            raise ValueError(path)
        now = date(*stamp(ts)[:3])
        if baseline is None:
            baseline = now
        pos = raw.index(b"\ncountries={")
        current = {}
        for side in SIDES:
            co = section(raw, side.encode(), 1, pos)
            latest[side] = set(x.decode() for x in re.findall(rb'\n\t{3}completed="([^"]+)"', section(co, b"focus", 2)))
            for name, flags in status(co).items():
                if name not in data or data[name]["tag"] != side:
                    continue
                current[name] = flags
                first_seen.setdefault(name, now)
                for change in sorted(flags - previous.get(name, set())):
                    actions[name].append((now, change))
                    details.append(dict(day=str(now), tag=side, decision=name, state=change, receiver="", unit="", evidence=""))
            # WGN_Wagner_3 names are automatic and have no stable script ID.
            # Match only a single logged completion with fresh IDs on its template.
            if side == "WGN" and now != baseline and len(wgn_dates[now]) == 1:
                template = wgn_template(raw)
                if template:
                    for uid, values in unit_data(co).items():
                        if uid not in ever and values[1] == template:
                            introduced[wgn_dates[now][0]].append((now, side, uid, "WGN_Wagner_3"))
            for uid, sid, title in unit_keys(co):
                if uid in ever:
                    continue
                ever.add(uid)
                if now == baseline:
                    continue
                # Some data files reuse scripted IDs across unit groups. Resolve
                # those by their actual name, never by the colliding number alone.
                possible = sources.get(sid, set())
                by_name = sources.get(title, set())
                matching = (possible & by_name) or by_name or possible
                if len(matching) == 1:
                    name = next(iter(matching))
                    proof = sid if name in possible and len(possible) == 1 else title
                    introduced[name].append((now, side, uid, proof))
                elif side == "RUS" and len(possible & by_name) == 2:
                    shared.append((now, side, uid, sid, possible & by_name))
        previous = current
    # All recipients must be visited before the two original timers are known.
    for day, side, uid, sid, candidates in shared:
        source = unique_mobilization(candidates, day, actions)
        if source:
            introduced[source].append((day, side, uid, f"{sid} + name + completion day"))
    records = []
    logged = Counter(re.findall(r"\bDecision\s+([A-Za-z0-9_]+)", log))
    for name, spec in data.items():
        changes = actions[name]
        matches = []
        for day, side, uid, source in introduced[name]:
            if source == "WGN_Wagner_3" or any(abs((day - when).days) <= 1 or (
                    stage in ("active", "decision_to_remove", "taken") and
                    abs((day - when).days - spec["days"]) <= 1) for when, stage in changes):
                matches.append((side, uid, source))
                details.append(dict(day=str(day), tag=spec["tag"], decision=name, state="new_id", receiver=side,
                                    unit=f"{uid[0]}/{uid[1]}", evidence=f"{source}"))
        record = {k: v for k, v in spec.items() if k not in ("ids", "names", "body")}
        record["script_sources"] = record["forced_by"]
        # This is a bookmark-specific on_startup, not a recurring auto-click.
        if (name == "UKR_Form_46_aeromobylna" and baseline == date(2022, 1, 2)
                and record["forced_by"] == "common/on_actions/ES_scenarios_on_actions.txt"):
            record["forced_by"] = ""
        record.update(first=str(first_seen.get(name, "")), inherited=int(first_seen.get(name) == baseline),
                      observed=int(bool(changes)), active=sum(state in ("active", "decision_to_remove") for _, state in changes),
                      completed=int(any(state in ("completed", "re_enable_cooldown", "decision_to_re_enable") for _, state in changes)),
                      logs=logged[name], missing_focus=" ".join(f for f in spec["focuses"].split() if f not in latest[spec["tag"]]),
                      matched_ids=len({u for _, u, _ in matches}),
                      receivers=" ".join(sorted({s for s, _, _ in matches})))
        if name.startswith("WGN_prisoner_recruitment_decision_") and logged[name]:
            record["completed"] = 1
        records.append(record)
    out = root / "metrics"
    write_csv(out / f"{label}-decisions.csv", records)
    write_csv(out / f"{label}-decision-events.csv", sorted(details, key=lambda r: (r["day"],r["tag"],r["decision"])))
    for tag in SIDES:
        subset = [r for r in records if r["tag"] == tag and not r["mission"] and not r["forced_by"]]
        print(label, tag, len(subset), "observed",sum(r["observed"] for r in subset), "logged",
              sum(bool(r["logs"]) for r in subset), "with matched IDs", sum(bool(r["matched_ids"]) for r in subset), flush=True)


def monthly(root, name):
    """Sample status on month boundaries without inferring the actual event date."""
    folder = root / name
    details, _ = verify(folder)
    settings = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    specs = catalog(root / "builds" / settings["variant"], folder / "overlay")
    rows = []
    for ts, path in saves(folder):
        if stamp(ts)[2] != 1:
            continue
        raw, when, digest = payload(path)
        if when != ts:
            raise ValueError(path)
        day = date(*stamp(ts)[:3]).isoformat()
        pos = raw.index(b"\ncountries={")
        for side in SIDES:
            country = section(raw, side.encode(), 1, pos)
            selected = status(country)
            focus = section(country, b"focus", 2)
            flags = section(country, b"flags", 2)
            # This scripted number is deliberately reused in the second
            # stage. Record the engine identity as well to detect replacement.
            ukrainian_slot = ""
            if side == "UKR":
                ukrainian_slot = " ".join(f"{a}/{b}" for (a, b), number, _ in unit_keys(country)
                                          if number == 11004710)
            for key, spec in specs.items():
                if spec["tag"] != side or spec["mission"] or spec["forced_by"]:
                    continue
                if not (key in selected or key.startswith("DPR_expand_") or key == "UKR_Form_47_mekhanizovana"):
                    continue
                rows.append(dict(day=day, sha=digest, tag=side, decision=key,
                                 states=" ".join(sorted(selected.get(key, []))),
                                 engine_id_11004710=ukrainian_slot if key == "UKR_Form_47_mekhanizovana" else "",
                                 dpr_expansion=int(b'completed="DPR_Expansion_of_the_NM_DPR"' in focus) if side == "DPR" else "",
                                 ukr_first=int(b'UKR_Form_47_mekhanizovana_executed_flag={' in flags) if side == "UKR" else "",
                                 ukr_done=int(b'UKR_Form_47_mekhanizovana_hide_flag={' in flags) if side == "UKR" else ""))
    if not rows or rows[-1]["sha"] != details["final"]:
        raise ValueError(f"Missing last monthly save in {name}")
    write_csv(root / "metrics" / (name + "-monthly-status.csv"), rows)
    print(name, len(rows), "monthly decision records", flush=True)


def opportunities(root, name, seed=None):
    """Count weekly samples that pass copied country checks before an observed action.

    This cannot measure hidden engine restrictions, a one-hour opportunity or the
    order of decisions in the AI queue. A logged end can refer to a pre-existing timer.
    """
    folder = root / name
    report, trace = verify(folder)
    config = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    specs = catalog(root / "builds" / config["variant"], folder / "overlay")
    before = set()
    if report["seed"]:
        if seed is None:
            raise ValueError("A matched seed is required")
        raw, _, checksum = payload(seed)
        if checksum != report["seed"]:
            raise ValueError("Unrelated initial position")
        pos = raw.index(b"\ncountries={")
        for tag in SIDES:
            before.update(status(section(raw, tag.encode(), 1, pos)))
    events = defaultdict(Counter)
    history = defaultdict(list)
    for line in trace:
        match = re.search(r"ES-FORM (possible|start|end|cancel|timeout) (\w+)", line)
        if not match or match[2] not in specs:
            continue
        kind, key = match.groups()
        if kind != "possible":
            events[key][kind] += 1
            continue
        dates = re.findall(r"\[(\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,2})\]", line[:match.start()])
        nums = dict(re.findall(r"(\w+)=(-?[\d.]+)", line[match.end():]))
        if not dates or not {"pp", "cost", "mp", "cp"} <= nums.keys():
            raise ValueError(line)
        day = date(*stamp(dates[-1])[:3]).isoformat()
        if not events[key] and key not in before:
            history[key].append((day, float(nums["pp"]), int(nums["cost"])))
    rows = []
    for key, spec in sorted(specs.items()):
        if spec["mission"]:
            continue
        seen = history[key]
        affordable = [day for day, pp, cost in seen if cost == 0 or pp >= cost]
        rows.append(dict(tag=spec["tag"], decision=key, already_recorded=int(key in before),
                         scripted=spec["forced_by"], possible_weeks=len(seen),
                         with_budget=len(affordable), first_affordable=affordable[0] if affordable else "",
                         first_check=seen[0][0] if seen else "", last_check=seen[-1][0] if seen else "",
                         started=events[key]["start"], finished=events[key]["end"],
                         cancelled=events[key]["cancel"]))
    write_csv(root / "metrics" / (name + "-eligibility.csv"), rows)
    print(name, "decisions with effect logs", len([k for k, c in events.items() if c]),
          "weekly samples with budget and no effect in the interval",
          [r["decision"] for r in rows if r["with_budget"] >= 3 and not events[r["decision"]]][:30])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("names", nargs="+")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--opportunities", action="store_true")
    modes.add_argument("--monthly", action="store_true")
    parser.add_argument("--seed", type=Path)
    opts = parser.parse_args()
    for label in opts.names:
        if opts.monthly:
            monthly(opts.root, label)
        elif opts.opportunities:
            opportunities(opts.root, label, opts.seed)
        else:
            inspect(opts.root, label)
