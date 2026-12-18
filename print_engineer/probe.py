#!/usr/bin/env python3
"""What is in a model folder, before any change. Usage: print-engineer probe <folder>
Writes <folder>/probe.md and probe.json: each mesh, each declared mate and its fit row, each bought part and where its
size comes from, the parts that must be measured first, and the directions each part can still move (hold.py).
It reports and does not judge: exit 0 always."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import trimesh  # noqa: E402

from print_engineer import hold, bought, check, fits, report  # noqa: E402

MESHES = (".stl", ".3mf", ".obj")


def _json(folder, name, problems):
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        problems.append(f"{name} could not be read: {e}")
        return None


def _mesh(path):
    try:
        m = trimesh.load(path, force="mesh")
        m.merge_vertices()
        return {"size": [round(float(v), 2) for v in m.extents], "volume": round(float(m.volume), 1),
                "bodies": len(m.split(only_watertight=False))}
    except Exception as e:  # report it, keep going
        return {"error": f"{type(e).__name__}: {e}"}


def _fit(mate):
    if mate.get("kind") in ("snap", "screw"):
        return None     # judged on bending (strength.py) or on its holes (screws.py), not on a gap
    try:
        row = fits.row(mate.get("kind"), mate.get("material"))
    except KeyError:
        return None
    return {"gap": row.gap, "tight_min": row.tight_min if row.tight_min is not None else fits.TIGHT_MIN.get(row.kind), "loose_limit": row.loose_limit,
            "rank": row.rank, "source": row.source}


def _free(folder, assembly):
    if assembly is None:
        return {"not checked": "no readable assembly.json"}
    rows = check.run(folder)["hold"]
    broken = [r["why"] for r in rows if r["step"] is None and r["part"] == "assembly.json"]
    if broken:
        return {"not checked": broken[0]}
    last = len(assembly["steps"])
    out = {}
    for r in rows:
        stage = "assembled" if r["step"] == last else "covers_off" if r["step"] == "covers_off" else None
        # keep-out rows have no step: the modelled pose is blocked at both stages
        stages = ("assembled", "covers_off") if r["direction"] == "keep-out" else (stage,) if stage else ()
        for part in r["part"].split(" | ") if stages else ():     # a "fixed" row names both bodies
            moves = out.setdefault(part, {"assembled": [], "covers_off": []})
            for s in stages:
                reason = r.get("why")
                if reason == hold.REMOVAL_INCONCLUSIVE:
                    direction = "removal path unverified"
                elif ((r["status"] == "FAIL" and reason != "removable part cannot come out")
                      or (r["status"] == "NOTE" and reason == "removable by design")):
                    direction = r["direction"]
                else:
                    continue
                if direction not in moves[s]:
                    moves[s].append(direction)
    for moves in out.values():
        for found in moves.values():      # free directions first, then the failure word
            found.sort(key=lambda d: d in ("chain", "fixed", "keep-out", "removal path unverified"))
    return out


def probe(folder):
    problems = []
    try:
        registry = bought.load(folder)
    except (OSError, ValueError) as e:
        problems.append(f"bought-parts.json could not be read: {e}")
        registry = {"parts": {}, "caliper": {}}
    files = [os.path.join(folder, n) for n in hold.models(folder, MESHES)]
    out = {"meshes": {os.path.basename(p): _mesh(p) for p in files}, "mates": [], "missing": [], "bought": {},
           "caliper": {n: c["measure"] for n, c in registry["caliper"].items()}, "free": {}, "problems": problems}
    mates = _json(folder, "mates.json", problems)
    if mates is None:
        return out
    assembly = _json(folder, "assembly.json", problems)
    named = []
    try:
        out["mates"] = [dict({k: m.get(k) for k in ("a", "b", "kind", "material")}, row=_fit(m)) for m in mates]
        named = [m[k] for m in out["mates"] for k in ("a", "b")]
        for item in (i for step in (assembly or {}).get("steps", []) for i in step["add"]):
            if isinstance(item, str):
                named.append(item)
                continue
            name = item["part"].removeprefix("bought:")
            if name in registry["caliper"]:
                out["bought"][name] = {"source": None, "measure_first": registry["caliper"][name]["measure"]}
            else:
                part = registry["parts"].get(name, {})
                out["bought"][name] = {k: part.get(k) for k in ("source", "ref", "size")}
        out["missing"] = sorted({n for n in named if isinstance(n, str) and not n.startswith("bought:")
                                 and not os.path.isfile(os.path.join(folder, n))})
        out["free"] = _free(folder, assembly)
    except Exception as e:  # a wrongly shaped file is a finding, not a crash
        problems.append(f"mates.json or assembly.json has the wrong shape: {type(e).__name__}: {e}")
    return out


def markdown(folder, r):
    lines = [f"# Probe: {os.path.basename(os.path.realpath(folder))}", "", "## Meshes (size and volume in mm)"]
    for name, m in r["meshes"].items():
        lines.append(f"- {name}: {m['error']}" if "error" in m else
                     f"- {name}: {' x '.join(map(str, m['size']))}, {m['volume']} mm3, {m['bodies']} body(ies)")
    lines += [f"- missing: {name} (named in the files, but not in the folder)" for name in r["missing"]]
    lines += ["", "## Mates"]
    if not r["mates"]:
        lines.append("- no mates declared")
    for m in r["mates"]:
        row = m["row"]
        fit = (f"gap {row['gap']} mm per side, from: {row['source']} [{row['rank']}]" if row else
               "bending check, no gap row" if m["kind"] == "snap" else
               "screw join: hole rows from screw-rows.json" if m["kind"] == "screw" else "no fit row: print a test piece first")
        lines.append(f"- {m['a']} to {m['b']}: {m['kind']}, {m['material']}: {fit}")
    lines += ["", "## Bought parts"]
    for name, p in r["bought"].items():
        lines.append(f"- {name}: measure it first ({p['measure_first']})" if p.get("measure_first") else
                     f"- {name}: size {p['size']} from {p['source']}, {p['ref']}")
    if not r["bought"]:
        lines.append("- none")
    lines += ["", "## Measure these with calipers before using them"]
    lines += [f"- {name}: {what}" for name, what in r["caliper"].items()]
    lines += ["", "## Which way each part can still move"]
    if "not checked" in r["free"]:
        lines.append(f"- not checked: {r['free']['not checked']}")
    elif not r["free"]:
        lines.append("- nothing to check")
    else:
        for part, moves in r["free"].items():
            lines.append(f"- {part}: assembled: {', '.join(moves['assembled']) or 'held'}; "
                         f"cover off: {', '.join(moves['covers_off']) or 'held'}")
    if r["problems"]:
        lines += ["", "## Problems"] + [f"- {p}" for p in r["problems"]]
    return "\n".join(lines) + "\n"


def main(folder):
    if not os.path.isdir(folder):
        print(f"{folder}: not a folder")
        return
    r = probe(folder)
    text = markdown(folder, r)
    report.write_text(os.path.join(folder, "probe.json"), json.dumps(r, indent=1))
    report.write_text(os.path.join(folder, "probe.md"), text)
    print(text, end="")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: probe.py <model folder>")
    main(sys.argv[1])
