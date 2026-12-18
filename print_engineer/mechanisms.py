"""The mechanism chooser: references/mechanisms.json, read once. `rank` orders the rows that fit a problem and your numbers.
Row = {"id", "problems", "mechanism", "use_when", "avoid_when", "failure_mode", "load_check", "test_piece", "parts",
"source", "label", "ranges", "limits", "wants", "requires", "library_part"}. A range or limit is [lo, hi], inclusive, null = open.
A range scores when the number is inside it; a limit only excludes. The order is the research order (README of the mechanism
research), a tie-break and not an engineering optimum: no load maths here."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
NUMBERS = ("ratio", "torque_nm", "speed_rpm", "travel_mm", "cycles", "rotation_deg", "load_n", "max_temp_c")
LABELS = ("KNOW", "KNOW-src", "KNOW snippet", "VENDOR", "INFER", "anecdote")
PROBLEMS = ("rotate-continuous", "reduce-speed", "transfer-distance", "shaft-to-hub", "roll-on-ground", "hold-bearing",
            "rotate-limited", "lock-open-close", "return-force", "convert-motion", "linear", "adjust", "seal", "enclose",
            "route-cable", "resist-vibration", "clamp-to-object", "join-sections")
# the requirements.rows consequence FAIL text; {} = the reason. tests assert it equals requirements.rows
REFUSED = ("consequence refused ({}): print-engineer does not design parts whose failure can injure someone, start a fire, "
           "or involve a road vehicle, pressure, mains power, a child or food; use a certified bought part")
NO_SOURCE_TEXT = "NONE: no sourced row fits; see OUT lines"
TEXT = ("id", "mechanism", "use_when", "failure_mode", "load_check", "test_piece", "parts", "source", "label")
# copy of requirements._clean (requirements.py stays frozen, gate G7)
def _clean(s):
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" if ord(c) < 256 else f"\\u{ord(c):04x}" for c in str(s))

with open(os.path.join(HERE, "references", "mechanisms.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)
ROWS, NEEDS, NO_SOURCE = DATA["rows"], DATA["needs"], DATA["no_source"]


def _span(pair):
    lo, hi = pair
    return float("-inf") if lo is None else lo, float("inf") if hi is None else hi


def _show(pair):
    return "[" + ", ".join("-" if x is None else f"{x:g}" for x in pair) + "]"


def table_errors(data):
    """One line per problem in a table; [] when it is whole."""
    errors, seen = [], set()
    parts = {n[:-3] for n in os.listdir(os.path.join(HERE, "parts")) if n.endswith(".py") and n != "__init__.py"}
    for row in data["rows"]:
        who = row.get("id") or "?"
        required = ("id", "problems", "ranges", "limits", "wants", "avoid_when", "requires",
                    "library_part", *TEXT[1:])
        for key in dict.fromkeys(required):
            if key not in row:
                errors.append(f"{who}: missing key {key}")
        if any(key not in row for key in required):
            continue
        if who in seen:
            errors.append(f"{who}: duplicate id")
        seen.add(who)
        errors += [f"{who}: {k} is empty" for k in ("source", "failure_mode", "use_when", "test_piece", "label")
                   if not str(row.get(k) or "").strip()]
        if row.get("label") and row["label"] not in LABELS:
            errors.append(f"{who}: label {row['label']} is not one of {', '.join(LABELS)}")
        errors += [f"{who}: problem {p} unknown" for p in row.get("problems", []) if p not in PROBLEMS]
        errors += [f"{who}: need word {w} not in needs" for k in ("avoid_when", "wants", "requires")
                   for w in row.get(k, []) if w not in data["needs"]]
        for k in ("ranges", "limits"):
            for key, pair in row.get(k, {}).items():
                if key not in NUMBERS:
                    errors.append(f"{who}: {k} key {key} is not a number name")
                elif _span(pair)[0] > _span(pair)[1]:
                    errors.append(f"{who}: {k} {key} has lo above hi")
        if row.get("library_part") and row["library_part"] not in parts:
            errors.append(f"{who}: library_part {row['library_part']} is not in print_engineer/parts")
        if row.get("source") and "http" not in row["source"] and who != "iglidur-printed":
            errors.append(f"{who}: source has no link")
    return errors


def _out(row, numbers, needs):
    """The first reason a row is out, else None."""
    for k in ("ranges", "limits"):
        for key, pair in row[k].items():
            lo, hi = _span(pair)
            if key in numbers and not lo <= numbers[key] <= hi:
                return f"{key} {numbers[key]:g} outside {_show(pair)}"
    if not set(row["requires"]) <= set(needs):
        return "needs all of: " + ", ".join(row["requires"])
    hit = [w for w in row["avoid_when"] if w in needs]
    return "avoid when: " + ", ".join(hit) if hit else None


def rank(problem, numbers, needs, rows=None):
    """(ranked rows with a "score", [(row, reason)] out, [number keys to ask for])."""
    ranked, out, asks = [], [], []
    for row in ROWS if rows is None else rows:
        if problem not in row["problems"]:
            continue
        why = _out(row, numbers, needs)
        if why:
            out.append((row, why))
            continue
        score = sum(k in numbers for k in row["ranges"]) + sum(w in needs for w in row["requires"] + row["wants"])
        ranked.append({**row, "score": score})
        asks += [k for k in (*row["ranges"], *row["limits"]) if k not in numbers and k not in asks]
    return sorted(ranked, key=lambda r: -r["score"]), out, asks     # sorted is stable: ties keep the research order


def _beats(problem, numbers, needs, id2, id1, rows):
    """True only when a change makes id2 the first ranked row."""
    ids = [r["id"] for r in rank(problem, numbers, needs, rows)[0]]
    return bool(ids and ids[0] == id2)


def _valid(key, v):
    """The CLI's own number rules (main): finite; ratio over 0; others 0 or more except max_temp_c."""
    import math
    return v is not None and math.isfinite(v) and (v > 0 if key == "ratio" else key == "max_temp_c" or v >= 0)


def second(problem, numbers, needs, rows=None):
    """The SECOND line: each single change that puts the runner-up above the leader, found by ranking again. [] with one candidate."""
    ranked = rank(problem, numbers, needs, rows)[0]
    if len(ranked) < 2:
        return []
    first, other = ranked[0], ranked[1]
    clauses = []
    for w in other["wants"]:
        if w not in needs and _beats(problem, numbers, needs + [w], other["id"], first["id"], rows):
            clauses.append(f"you also need: {w}")
    tried = set()
    for k in ("ranges", "limits"):      # a number outside the leader's bound, inside the runner-up's
        for key, pair in other[k].items():
            mine = {**first["limits"], **first["ranges"]}.get(key)
            if mine is None:
                continue
            lo, hi = _span(mine)
            for v in pair:
                if not _valid(key, v) or lo <= v <= hi or (key, v) in tried:
                    continue
                tried.add((key, v))
                if _beats(problem, {**numbers, key: v}, needs, other["id"], first["id"], rows):
                    clauses.append(f"{key}={v:g}")
    for key, pair in other["ranges"].items():
        if key in numbers:
            continue
        lo, hi = pair
        mid = (lo + hi) / 2 if lo is not None and hi is not None else None
        for value in (lo, hi, mid):     # first value inside the runner-up's range that makes it RANK 1
            if not _valid(key, value) or (key, value) in tried:
                continue
            tried.add((key, value))
            if _beats(problem, {**numbers, key: value}, needs, other["id"], first["id"], rows):
                clauses.append(f"{key}={value:g}")
                break
    for k in ("ranges", "limits"):
        for key, pair in first[k].items():
            if key in numbers or key in other["ranges"] or key in other["limits"]:
                continue        # a number outside the leader's bound drops it and leaves the runner-up eligible
            lo, hi = pair
            past_lo = None if lo is None else lo - 1 if key == "max_temp_c" else lo / 2
            for words, bound, probe in (("over", hi, None if hi is None else hi + 1), ("under", lo, past_lo)):
                if bound is not None and _valid(key, probe) and probe != bound and \
                        _beats(problem, {**numbers, key: probe}, needs, other["id"], first["id"], rows):
                    clauses.append(f"{key} is {words} {bound:g}")     # proven with a probe just past the bound
    if clauses:
        return [f"SECOND {other['id']} wins if " + "; or ".join(clauses)]
    if other["score"] == first["score"]:
        return [f"SECOND {other['id']}: ranked lower by research order only"]
    got = [w for w in needs if w in first["requires"] + first["wants"]] + [k for k in NUMBERS if k in numbers and k in first["ranges"]]
    return [f"SECOND {other['id']}: scored {other['score']} vs {first['score']}; {first['id']} matched {', '.join(got)}"]


def _err(text):
    import sys
    print(_clean(text), file=sys.stderr)
    return 2


def main(a):
    """`print-engineer choose`: exit 0 with a pick, 1 refused or nothing fits, 2 input problem."""
    import math
    from print_engineer import requirements
    needs = list(dict.fromkeys(a.need))
    unknown = [w for w in needs if w not in NEEDS]
    numbers, where = {}, {}
    flagged = {k: getattr(a, k) for k in NUMBERS if getattr(a, k) is not None}
    if a.folder:
        if a.consequence or a.risk:
            return _err("give consequence in requirements.json or by flag, not both")
        if not os.path.isdir(a.folder):
            return _err(f"{a.folder}: not a folder")
        try:
            req = requirements.load(a.folder)
        except ValueError as e:
            return _err(str(e))
        if req is None:
            return _err("requirements.json: missing (see references/materials.md)")
        filed = {k: req["motion"][k] for k in ("torque_nm", "speed_rpm", "travel_mm", "cycles")}
        filed["max_temp_c"] = req["environment"]["max_temp_c"]
        for k, v in filed.items():
            if v != "none":
                numbers[k], where[k] = v, "file"
    else:
        if not a.consequence and not a.risk:
            return _err("give a folder with requirements.json, or --consequence low|medium|high")
        req = {"consequence": a.consequence or "low", "risks": list(a.risk)}      # any risk refuses whatever the consequence
    try:
        requirements.safety_factor(req)
    except requirements.Refused as e:
        print("REFUSED " + REFUSED.format(e))
        return 1
    if unknown:
        return _err(f"unknown need {unknown[0]}: use one of {', '.join(NEEDS)}")
    if "ratio" in flagged and not (math.isfinite(flagged["ratio"]) and flagged["ratio"] > 0):
        return _err("ratio must be a number over 0")
    if any(not math.isfinite(v) for v in flagged.values()):
        return _err("numbers must be finite")
    if any(v < 0 for k, v in flagged.items() if k != "max_temp_c"):
        return _err("numbers must be finite and 0 or more")
    for k, v in flagged.items():
        numbers[k], where[k] = v, "flag"
    ranked, out, asks = rank(a.problem, numbers, needs)
    shown = " ".join(f"{k}={numbers[k]:g} ({where[k]})" for k in NUMBERS if k in numbers) or "no numbers"
    print(f"CHOOSE {a.problem}: {shown}; needs {', '.join(needs) or 'none'}")
    for k in asks:
        print(f"ASK {k}: the pick changes with it")
    for n, row in enumerate(ranked, 1):
        unchecked = [k for k in dict.fromkeys((*row["ranges"], *row["limits"])) if k not in numbers]
        print(f"RANK {n} {row['id']}: {row['mechanism']} - score {row['score']} - fails by {row['failure_mode']} - "
              f"test piece {row['test_piece']} - {row['label']}, {row['source']}" + (
                  " (unchecked: " + ", ".join(unchecked) + ")" if unchecked else ""))
        print(f"  use when {row['use_when']}")
        if row["avoid_when"]:
            print("  avoid when " + ", ".join(row["avoid_when"]))
        print(f"  load check {row['load_check']}")
        print(f"  made as {row['parts']}")
        if row["library_part"]:
            print(f"  part {row['library_part']}")
    if len(ranked) > 1:
        print("\n".join(second(a.problem, numbers, needs)))
    for row, why in out:
        print(f"OUT {row['id']}: {why}")
    for item in NO_SOURCE:
        if a.problem in item["problems"]:
            print(f"NO-SOURCE {item['mechanism']}: {item['why']} (not ranked)")
    if not ranked:
        print(NO_SOURCE_TEXT)
    return 0 if ranked else 1
