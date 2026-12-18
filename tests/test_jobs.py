"""Item 2: parts that print joined are one print job (jobs.py), used by printable, slice-sweep, export and orient."""
import json

import pytest
import trimesh

from print_engineer import cli, jobs, orient, printable


def box(x0, x1, y0=0, y1=10, z0=0, z1=10):
    m = trimesh.creation.box((x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def folder(tmp_path, parts, mates, entries=None):
    for name, m in parts.items():
        m.export(tmp_path / name)
    (tmp_path / "mates.json").write_text(json.dumps(mates))
    (tmp_path / "print.json").write_text(json.dumps({"parts": entries or {n: {"up": [0, 0, 1]} for n in parts}}))
    return str(tmp_path)


def link(a, b, kind="print-in-place"):
    return {"a": a, "b": b, "kind": kind, "material": "PLA"}


PARTS = {"a.stl": box(0, 10), "b.stl": box(10, 20), "c.stl": box(20, 30), "d.stl": box(40, 50)}


def test_links_are_transitive_and_a_lone_part_keeps_its_name(tmp_path):
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl"), link("b.stl", "c.stl", "pivot-hold"), link("c.stl", "d.stl", "glue")])
    got = jobs.read(f)
    assert [j["name"] for j in got] == ["a.stl+b.stl+c.stl", "d.stl"]
    assert [j["joined"] for j in got] == [True, False]


def test_members_with_another_up_or_infill_are_a_problem(tmp_path):
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1], "infill": 25}})
    assert "same up, infill and walls" in jobs.read(f)[0]["problem"]
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1], "infill": 15}, "b.stl": {"up": [0, 0, 2], "infill": 15}})
    assert jobs.read(f)[0]["problem"] is None
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1], "infill": 15}, "b.stl": {"up": [0, 0, 1]}})
    assert jobs.read(f)[0]["problem"] is not None          # omitted = the preset's value, which need not be 15


@pytest.mark.parametrize("a, b", [({}, {"infill": 15}), ({"infill": 15}, {}), ({"infill": 15}, {"infill": 15}),
                                  ({"walls": 3}, {}), ({}, {})])
def test_a_joined_job_does_not_depend_on_member_order(tmp_path, a, b):
    """Review F5: both member orders give the same verdict and the same slicer flags."""
    got = []
    for first, second in ((a, b), (b, a)):
        f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
                   {"a.stl": {"up": [0, 0, 1], **first}, "b.stl": {"up": [0, 0, 1], **second}})
        [job] = jobs.read(f)
        got.append((job["problem"] is None, jobs.slice_flags(job["entry"]) if job["problem"] is None else None))
    assert got[0] == got[1]
    assert got[0][0] == (a == b)


def test_members_with_other_walls_are_a_problem(tmp_path):
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1], "walls": 3}, "b.stl": {"up": [0, 0, 1], "walls": 4}})
    problem = jobs.read(f)[0]["problem"]
    assert "a.stl and b.stl" in problem and "same up, infill and walls" in problem and "\n" not in problem
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1], "walls": 2}, "b.stl": {"up": [0, 0, 1]}})
    assert jobs.read(f)[0]["problem"] is not None          # raw values: absent is not the same as 2
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1], "walls": 3}, "b.stl": {"up": [0, 0, 1], "walls": 3}})
    assert jobs.read(f)[0]["problem"] is None


def test_the_job_mesh_is_the_members_in_place(tmp_path):
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")])
    job = jobs.read(f)[0]
    work = tmp_path / "w"
    work.mkdir()
    path = jobs.stl(f, job, str(work))
    assert path.endswith("a+b.stl") and jobs.size_text(path) == " job size 20.0 x 10.0 x 10.0 mm"


def test_printable_judges_a_joined_job_once_and_names_its_size(tmp_path, monkeypatch):
    f = folder(tmp_path, {"a.stl": box(0, 200), "b.stl": box(200, 340)}, [link("a.stl", "b.stl")])
    seen = []
    monkeypatch.setattr(printable, "check_part", lambda path, e, listed, profile=(): (seen.append(path),
                        printable._result("too big"))[1])
    monkeypatch.setattr(printable, "check_wall", lambda path: {"status": "PASS"})
    result = printable.run(f)
    assert list(result["parts"]) == ["a.stl+b.stl"] and len(seen) == 1
    assert result["parts"]["a.stl+b.stl"]["reason"] == "too big job size 340.0 x 10.0 x 10.0 mm"
    assert set(result["walls"]) == {"a.stl", "b.stl"}


def test_a_lone_part_row_has_no_size(tmp_path, monkeypatch):
    f = folder(tmp_path, {"a.stl": box(0, 10)}, [])
    monkeypatch.setattr(printable, "check_part", lambda *a, **k: printable._result("nope"))
    monkeypatch.setattr(printable, "check_wall", lambda path: {"status": "PASS"})
    assert printable.run(f)["parts"]["a.stl"]["reason"] == "nope"


def test_orient_and_slice_sweep_name_the_job_of_a_joined_part(tmp_path, capsys):
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")])
    assert orient.main(f + "/b.stl") == 2
    assert "a.stl+b.stl" in capsys.readouterr().err
    assert cli.main(["slice-sweep", f, "--part", "a.stl"]) == 2
    assert "--part a.stl+b.stl" in capsys.readouterr().err


def test_export_writes_one_project_per_job_from_the_merged_mesh(tmp_path, monkeypatch):
    from print_engineer import export
    f = folder(tmp_path, PARTS, [link("a.stl", "b.stl")])
    parts = export._parts(f, str(tmp_path))
    assert [name for name, _, _ in parts] == ["a.stl+b.stl", "c.stl", "d.stl"]
    assert trimesh.load(parts[0][1], force="mesh").extents.tolist() == [20, 10, 10]
    assert parts[1][1] == str(tmp_path / "c.stl")


def test_two_jobs_with_the_same_file_names_keep_their_own_mesh(tmp_path):
    from print_engineer import export
    (tmp_path / "left").mkdir()
    (tmp_path / "right").mkdir()
    parts = {f"{side}/{n}.stl": box(x, x + 10, z1=high) for side, high in (("left", 5), ("right", 40))
             for n, x in (("arm", 0), ("fork", 10))}
    f = folder(tmp_path, parts, [link("left/arm.stl", "left/fork.stl"), link("right/arm.stl", "right/fork.stl")])
    work = tmp_path / "w"
    work.mkdir()
    assert [trimesh.load(p, force="mesh").extents[2] for _, p, _ in export._parts(f, str(work))] == [5, 40]


@pytest.mark.parametrize("entries, mates", [
    ({"a.stl": {"up": ["x", 0, 1]}, "b.stl": {"up": ["x", 0, 1]}}, [link("a.stl", "b.stl")]),
    ({"a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1]}}, [link(["a.stl"], "b.stl")])])
def test_bad_joined_input_is_one_line_never_a_traceback(tmp_path, capsys, entries, mates):
    from print_engineer import export
    f = folder(tmp_path, {"a.stl": box(0, 10), "b.stl": box(10, 20)}, mates, entries)
    with pytest.raises(ValueError, match="print.json|mates.json"):
        jobs.read(f)
    assert cli.main(["slice-sweep", f]) == 2
    assert "usage error" in capsys.readouterr().err
    with pytest.raises(export.InputError):
        export._parts(f, str(tmp_path))


def test_slice_sweep_gives_a_joined_job_with_a_missing_file_a_fail_row(tmp_path, capsys, monkeypatch):
    import contextlib
    from print_engineer import printers
    monkeypatch.setattr(printers, "chosen", lambda printer: contextlib.nullcontext(((), "test printer")))
    f = folder(tmp_path, {"a.stl": box(0, 10)}, [link("a.stl", "b.stl")],
               {"a.stl": {"up": [0, 0, 1]}, "b.stl": {"up": [0, 0, 1]}})
    assert cli.main(["slice-sweep", f]) == 1
    assert "FAIL a.stl+b.stl" in capsys.readouterr().out
    assert "b.stl" in json.loads((tmp_path / "sweep.json").read_text())["parts"]["a.stl+b.stl"]["rows"][0]["reason"]


def test_two_profiles_with_the_same_file_name_keep_their_own_settings(tmp_path):
    from print_engineer import slice_gate
    paths = []
    for side in ("left", "right"):
        (tmp_path / side).mkdir()
        paths.append(tmp_path / side / "mine.json")
        paths[-1].write_text(json.dumps({"name": side}))
    out = tmp_path / "out"
    out.mkdir()
    flat = [slice_gate.flatten_profile(str(p), str(out)) for p in paths]
    assert [json.load(open(p))["name"] for p in flat] == ["left", "right"]


def test_a_damaged_member_is_named_and_never_left_out_of_the_job(tmp_path):
    f = folder(tmp_path, {"a.stl": box(0, 10), "b.stl": box(10, 20)}, [link("a.stl", "b.stl")])
    (tmp_path / "b.stl").write_bytes(b"")
    with pytest.raises(ValueError, match="b.stl"):
        jobs.stl(f, jobs.read(f)[0], str(tmp_path))


def test_slice_sweep_survives_a_joined_member_of_any_broken_kind(tmp_path, capsys, monkeypatch):
    import contextlib
    from print_engineer import printers
    monkeypatch.setattr(printers, "chosen", lambda printer: contextlib.nullcontext(((), "test printer")))
    f = folder(tmp_path, {"a.stl": box(0, 10)}, [link("a.stl", "b.3mf")],
               {"a.stl": {"up": [0, 0, 1]}, "b.3mf": {"up": [0, 0, 1]}})
    (tmp_path / "b.3mf").write_bytes(b"not a zip")
    assert cli.main(["slice-sweep", f]) == 1
    assert "FAIL a.stl+b.3mf" in capsys.readouterr().out and (tmp_path / "sweep.json").exists()
