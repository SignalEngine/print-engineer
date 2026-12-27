#!/usr/bin/env python3
"""Which way up, which supports, how much infill? Real slices of every printed part.
Usage: print-engineer slice-sweep <folder> [--part a.stl] [--printer P] [--orca PATH]. Reads <folder>/print.json (printable.py's file; optional "infill" percent per part, default the process preset's) and
never writes it. Stage 1: print.json's "up" and the 3 biggest flat faces turned down, each with supports none, tree and
normal. A "none" row passes only if printable.check_part passes it; a supports row needs a clean slice and bed contact.
Winner: least support material, then shortest print. Stage 2: the winner again at other infills, for the reader to pick.
Every slice uses the profile of printers.chosen(--printer), as printable does.
Writes <folder>/sweep.json and sweep.md. Exit 0 = every swept part has a winner, 1 = a part has none,
2 = usage or setup, 3 = a part has none only because rows ran out of time (status TIMEOUT)."""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import trimesh

from print_engineer import jobs as jobslib
from print_engineer import printable, report

FLAT_FACES = 3
SUPPORTS = ("none", "tree", "normal")       # also the order that breaks a tie
INFILL_CHOICES = (15, 25, 40)         # the winner is also sliced at these; None = the preset's own infill
SAME_UP_DEG, MAX_UPS = 5, 4
SUPPORT_AREAS = re.compile(r"\((\d+) tree / \d+ bridges-free blocks\)")     # sweep.md wording only; sweep.json keeps the reason


def _flat_faces(mesh, top=FLAT_FACES):
    """The biggest coplanar face groups: area, normal, centroid, 2D extent (length x width)."""
    if len(mesh.facets) == 0:
        return []
    order = np.argsort(-mesh.facets_area)[:top]
    out = []
    for i in order:
        idx = mesh.facets[i]
        area = float(mesh.facets_area[i])
        normal = mesh.facets_normal[i]
        w = mesh.area_faces[idx]
        if w.sum() <= 0:  # all-degenerate facet: no meaningful centroid
            continue
        centroid = (mesh.triangles_center[idx] * w[:, None]).sum(axis=0) / w.sum()
        pts = np.unique(mesh.vertices[mesh.faces[idx]].reshape(-1, 3), axis=0)
        p2 = trimesh.transform_points(pts, trimesh.geometry.plane_transform(centroid, normal))[:, :2]
        ext = sorted(float(e) for e in trimesh.bounds.oriented_bounds_2D(p2)[1])
        out.append({"area_mm2": round(area, 1), "normal": [round(float(x), 3) for x in normal],
                    "centroid_mm": [round(float(x), 2) for x in centroid],
                    "length_mm": round(ext[1], 2), "width_mm": round(ext[0], 2)})
    return out


def jobs(cpus):
    return max(1, cpus // 4)                # one slice uses 3-4 cores


def candidates(up, faces):
    """print.json's `up`, then each flat face turned down, without repeats."""
    def unit(v):
        return [c / math.hypot(*v) for c in v]
    ups = [up]
    for face in faces:
        new = [-c + 0.0 for c in face["normal"]]                       # + 0.0: no "-0.0"
        if all(sum(a * b for a, b in zip(unit(new), unit(old))) < math.cos(math.radians(SAME_UP_DEG)) for old in ups):
            ups.append(new)
    return ups[:MAX_UPS]


def orientations(ups, faces):
    """[{"up", "name"}]: sweep.md shows the name, sweep.json keeps the vector. Face N = Nth biggest flat face."""
    out = [{"up": ups[0], "name": "as print.json"}]
    for up in ups[1:]:
        n = next(k for k, f in enumerate(faces, 1) if [-c + 0.0 for c in f["normal"]] == up)
        out.append({"up": up, "name": f"flat face {n} down ({faces[n - 1]['area_mm2']} mm2)"})
    return out


def rank(rows):
    """Indexes of the passing rows, best first."""
    def key(i):
        r = rows[i]
        return round(r["support_grams"] * 2), round(r["hours"] * 20), SUPPORTS.index(r["supports"]), i
    return sorted((i for i, r in enumerate(rows) if r["status"] == "PASS"), key=key)


def _row(up, supports, infill, reason=""):
    return {"up": up, "supports": supports, "infill": infill, "status": "FAIL", "reason": reason,
            "support_blocks": None, "support_grams": None, "grams": None, "hours": None}


def _reusing(run):
    """`run`, but the same script on the same mesh with the same arguments is not run again once
    it has answered. A run that failed or could not weigh its supports is tried again."""
    done = {}

    def once(deadline, script, stl, *args):
        with open(stl, "rb") as f:
            key = (script, hashlib.sha256(f.read()).digest(), args)
        if key in done:
            return done[key]
        result = run(deadline, script, stl, *args)
        if result[0] == 0 and "support grams: unknown" not in result[1]:
            done[key] = result
        return result

    return once


def _slice(row, stl, deadline, profile, entry, run):
    """Fills the row from one slice_gate.py run at the row's infill and the part's walls; PASS only when every number
    it needs was printed."""
    code, out = run(deadline, printable.SLICE_GATE, stl, "--supports", row["supports"],
                               *jobslib.slice_flags({**entry, "infill": row["infill"]}), *profile)
    if code != 0:
        row["reason"] = f"slice_gate.py exit {code}: {' '.join(out.split())[-300:]}"
        return

    def number(pattern):
        found = re.search(pattern, out, re.MULTILINE)
        return float(found.group(1)) if found else None

    row["hours"] = number(r"^print hours: ([\d.]+)$")
    row["grams"] = number(r"^material: ([\d.]+)g")
    if row["supports"] == "none":
        row["support_grams"] = 0.0          # a "none" row keeps check_part's tree-support block count
    else:
        blocks = number(r"^support feature blocks: (\d+)$")
        row["support_blocks"] = None if blocks is None else int(blocks)
        row["support_grams"] = number(r"^support grams: ([\d.]+)$")
    if row["hours"] is None or row["grams"] is None:
        row["reason"] = "slice_gate.py printed no print hours or material"
    elif row["support_grams"] is None:
        row["reason"] = "support grams unavailable"
    else:
        row["status"] = "PASS"


def _guarded(row, work):
    """One row under one deadline. Whatever goes wrong fails this row, not the sweep."""
    try:
        work(time.monotonic() + printable.TIMEOUT_S)
    except subprocess.TimeoutExpired:
        row.update(status="TIMEOUT", reason=f"timeout after {printable.TIMEOUT_S} s")
    except Exception as e:
        row.update(status="FAIL", reason=f"{type(e).__name__}: {e}")
    return row


def _orient(path, up, out, run):
    """(oriented stl, bed contact in mm2, fault): the fault is text, or the TimeoutExpired itself."""
    try:
        printable._oriented(path, up, out)
        text = run(time.monotonic() + printable.TIMEOUT_S, printable.VERIFY, out)[1]
        found = re.search(r"bed contact: (\d+) mm\^2", text)
        if not found:
            return out, None, "verify_model.py gave no bed contact figure"
        return out, int(found.group(1)), ""
    except subprocess.TimeoutExpired as e:
        return out, None, e
    except Exception as e:
        return out, None, f"{type(e).__name__}: {e}"


def _stage1(path, up, oriented, supports, entry, profile, run):
    stl, bed, fault = oriented
    row = _row(up, supports, entry["infill"])

    def work(deadline):
        if supports == "none":
            judged = printable.check_part(path, {**entry, "up": up}, None, profile, run)    # the one rule, at the part's settings
            row["support_blocks"] = judged["support_blocks"]
            if judged["status"] != "PASS":
                row.update(status=judged["status"], reason=judged["reason"])
                return
            deadline = time.monotonic() + printable.TIMEOUT_S           # check_part ran on its own budget
        elif isinstance(fault, subprocess.TimeoutExpired):
            raise fault
        elif fault:
            row["reason"] = fault
            return
        elif bed < printable.BED_MIN_MM2:
            row["reason"] = f"bed contact {bed} mm2 < {printable.BED_MIN_MM2} ({printable.BED_SOURCE})"
            return
        _slice(row, stl, deadline, profile, entry, run)

    return _guarded(row, work)


def sweep_part(path, entry, pool, profile=()):
    with tempfile.TemporaryDirectory() as work:
        up, infill = None, None
        problem = jobslib.settings_problem(os.path.basename(path), entry)
        if problem:
            up = entry.get("up") if isinstance(entry, dict) else None
            return {"rows": [_row(up, "none", infill, problem)], "winner": None, "infill_rows": []}
        try:
            infill = entry.get("infill")      # None: slice at the process preset's infill
            entry = {**entry, "infill": infill}     # every slice at the part's walls (not swept); rows set their infill
            up = entry["up"]
            printable._oriented(path, up, os.path.join(work, "check.stl"))      # a bad "up" or mesh stops here
            faces = _flat_faces(trimesh.load(path, force="mesh"))
            ups = candidates(up, faces)
            names = orientations(ups, faces)
        except Exception as e:
            return {"rows": [_row(up, "none", infill, f"{type(e).__name__}: {e}")], "winner": None, "infill_rows": []}
        run = _reusing(printable._run)
        turned = list(pool.map(lambda i: _orient(path, ups[i], os.path.join(work, f"up{i}.stl"), run), range(len(ups))))
        # "none" rows first: check_part makes the tree slice that the "tree" rows then reuse
        todo = [(i, s) for s in ("none", "normal", "tree") for i in range(len(ups))]
        got = dict(zip(todo, pool.map(lambda c: _stage1(path, ups[c[0]], turned[c[0]], c[1], entry, profile, run), todo)))
        rows = [got[i, s] for i in range(len(ups)) for s in SUPPORTS]
        order = rank(rows)
        if not order:
            return {"rows": rows, "winner": None, "infill_rows": [], "orientations": names}
        won = rows[order[0]]
        stl = turned[order[0] // len(SUPPORTS)][0]

        def again(percent):
            row = _row(won["up"], won["supports"], percent)
            row["support_blocks"] = won["support_blocks"]
            return _guarded(row, lambda deadline: _slice(row, stl, deadline, profile, entry, run))

        infills = list(pool.map(again, dict.fromkeys((infill, *INFILL_CHOICES))))
        return {"rows": rows, "winner": order[0], "infill_rows": infills, "orientations": names}


def _infill(percent):
    return "preset" if percent is None else f"{percent}%"


def _table(rows, labels, note, names):
    def cell(value, spec="{}"):
        return "-" if value is None else spec.format(value).replace("|", "/")

    lines = ["| | Up (model axes) | Supports | Infill | Result | Support g | Total g | Hours | Reason it failed |"
             + (" print.json supports note |" if note else ""),
             "|---" * (10 if note else 9) + "|"]
    for label, r in zip(labels, rows):
        up = None if r["up"] is None else names.get(json.dumps(r["up"]), json.dumps(r["up"]))
        cells = [label, cell(up), r["supports"], _infill(r["infill"]), r["status"],
                 cell(r["support_grams"], "{:.1f}"), cell(r["grams"], "{:.1f}"), cell(r["hours"], "{:.2f}"),
                 cell(SUPPORT_AREAS.sub(r"(slicer: \1 support areas)", " ".join(r["reason"].split())))]
        lines.append("| " + " | ".join(cells + ([cell(" ".join(note.split()))] if note else [])) + " |")
    return lines


def markdown(data):
    out = ["# Slicer sweep", "", f"Printer: {data['printer']}. The sweep does not change print.json."]
    for name, part in data["parts"].items():
        rows, won, note = part["rows"], part["winner"], part["print_json_supports_reason"]
        names = {json.dumps(o["up"]): o["name"] for o in part.get("orientations", [])}
        out += ["", f"## {name}", ""]
        if won is None:
            out += ["NO ROW PASSED", ""]
        else:
            w = rows[won]
            out += [f"USE THIS: {names.get(json.dumps(w['up']), json.dumps(w['up']))}, supports {w['supports']}, "
                    f"infill {_infill(w['infill'])}, " + (f"walls {part['walls']}, " if part.get("walls") is not None else "")
                    + f"{w['grams']:.1f} g, {w['hours']:.2f} h", ""]
            if w["supports"] != "none":
                out += ["The winner uses supports. It is a proposal until you approve the support.", ""]
        order = rank(rows)
        order += [i for i in range(len(rows)) if i not in order]
        out += _table([rows[i] for i in order], ["winner" if i == won else "" for i in order], note, names)
        if part["infill_rows"]:
            out += ["", "Winner at other infills:", ""]
            out += _table(part["infill_rows"], [""] * len(part["infill_rows"]), note, names)
    return "\n".join(out) + "\n"


PART_KEYS = ("rows", "winner", "infill_rows", "print_json_supports_reason")


def saved_problem(old):
    """Why a saved sweep.json cannot be merged into, or None. Checked once, before any slicing."""
    if not isinstance(old, dict):
        return f"top level is {type(old).__name__}, not an object"
    if not isinstance(old.get("printer"), str):
        return '"printer" is missing or not text'
    parts = old.get("parts")
    if not isinstance(parts, dict):
        return f'"parts" is {type(parts).__name__}, not an object'
    for name, kept in parts.items():
        missing = [k for k in PART_KEYS if not isinstance(kept, dict) or k not in kept]
        if missing:
            return f"part {name} has no {', '.join(missing)}"
    return None


def _lacks_infill(kept):
    """True when a saved row has no "infill" key (null is valid: the preset's; a missing key is not)."""
    return any(isinstance(r, dict) and "infill" not in r for k in ("rows", "infill_rows") if isinstance(kept.get(k), list)
               for r in kept[k])


def main(folder, part=None, printer=None):
    from print_engineer import printers      # here: it loads the OrcaSlicer profiles
    try:
        with open(os.path.join(folder, "print.json"), encoding="utf-8") as f:
            data = json.load(f)
        entries = data["parts"]
        if not isinstance(entries, dict) or not entries:
            raise ValueError('"parts" must be an object with at least one part')
        notes = {s["part"]: str(s["reason"]) for s in data.get("supports", [])}
    except Exception as e:
        print(f"usage error: print.json: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    try:
        cut = jobslib.stock(folder)
        todo = {j["name"]: j for j in jobslib.read(folder)}
    except ValueError as e:
        print(f"usage error: {e}", file=sys.stderr)
        return 2
    if part is not None and part not in todo:
        joined = next((n for n in todo if part in todo[n]["members"]), None)
        print(f"usage error: {part} prints in the job {joined}: use --part {joined}" if joined
              else f"usage error: {part} is not in print.json", file=sys.stderr)
        return 2
    for name, length in cut.items():
        print(f"NOTE {name}: {jobslib.note(length)}, not printed", flush=True)

    saved = os.path.join(folder, "sweep.json")
    try:
        with printers.chosen(printer) as (profile, label):
            print(f"printer: {label}", flush=True)
            result = {"printer": label, "parts": {}}
            if part is not None and os.path.exists(saved):   # read before slicing: a broken file stops the run, unharmed
                try:
                    with open(saved, encoding="utf-8") as f:
                        old = json.load(f)
                    why = saved_problem(old)
                except (OSError, ValueError) as e:
                    why = f"{type(e).__name__}: {e}"
                if why:
                    print(f"sweep.json is not a slice-sweep file: {why}; delete it or re-run without --part",
                          file=sys.stderr)
                    return 2
                if old["printer"] != label:     # one file, one printer: never mix two printers' rows
                    print(f"sweep.json was made for {old.get('printer')}; this run uses {label}: "
                          "re-run slice-sweep without --part", file=sys.stderr)
                    return 2
                result["parts"] = old["parts"]
                gone = [n for n in list(result["parts"])
                        if _lacks_infill(result["parts"][n])
                        or (n in todo and "+" in n
                            and result["parts"][n].get("members") != jobslib.member_key(todo[n]["members"]))]
                for n in gone:      # a joined key says nothing about which parts it joined: only "members" does
                    del result["parts"][n]
                if gone:
                    print(f"NOTE saved rows dropped (members or infill missing or changed, swept again if named): {', '.join(gone)}",
                          flush=True)
            ended = []
            with ThreadPoolExecutor(jobs(os.cpu_count() or 1)) as pool, tempfile.TemporaryDirectory() as joined_dir:
                for name in [part] if part is not None else list(todo):
                    job = todo[name]
                    if job["problem"]:
                        swept = {"rows": [_row(None, "none", None, job["problem"])], "winner": None, "infill_rows": []}
                    else:
                        try:
                            swept = sweep_part(jobslib.stl(folder, job, joined_dir), job["entry"], pool, profile)
                        except Exception as e:      # a joined member that cannot be read
                            swept = {"rows": [_row(None, "none", None, f"{name}: {e}")], "winner": None, "infill_rows": []}
                    swept["print_json_supports_reason"] = job["listed"]
                    swept["members"] = jobslib.member_key(job["members"])
                    if job["entry"].get("walls") is not None:
                        swept["walls"] = job["entry"]["walls"]
                    result["parts"][name] = swept
                    late = sum(r["status"] == "TIMEOUT" for r in swept["rows"])
                    ended.append("PASS" if swept["winner"] is not None else "TIMEOUT" if late else "FAIL")
                    if swept["winner"] is None:
                        print(f"{ended[-1]} {name}: no row passed"
                              + (f", {late} of {len(swept['rows'])} ran out of time" if late else ""), flush=True)
                    else:
                        w = swept["rows"][swept["winner"]]
                        print(f"PASS {name}: up={w['up']} supports={w['supports']} infill={_infill(w['infill'])} "
                              f"support={w['support_grams']:.1f}g total={w['grams']:.1f}g hours={w['hours']:.2f}",
                              flush=True)
                        if late:
                            print(f"NOTE {name}: {late} of {len(swept['rows'])} rows ran out of time, so a better way may be "
                                  "missing", flush=True)
    except printers.SetupError as e:
        print(e, file=sys.stderr)
        return 2

    report.write_text(saved, json.dumps(result, indent=1))
    report.write_text(os.path.join(folder, "sweep.md"), markdown(result))
    status = printable.overall(ended)
    if status == "TIMEOUT":
        print(printable.more_time())
    return {"PASS": 0, "TIMEOUT": 3}.get(status, 1)


if __name__ == "__main__":
    from print_engineer import cli
    sys.exit(cli.main(["slice-sweep", *sys.argv[1:]]))
