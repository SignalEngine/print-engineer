"""Fix round 2 F2: a report path that is a symlink or a hard link is replaced, never written through, and a linked
output folder is refused. Every listed site writes through print_engineer.report."""
import json
import os
import re
import subprocess
import sys

import pytest

from print_engineer import report

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITES = ["probe.py", "check.py", "view.py", "printable.py", "slice_sweep.py", "orient.py", "guide.py"]
PLAIN_WRITE = re.compile(r"""\bopen\(.*,\s*["'][wax]b?\+?["']|(?<!report)\.write_(text|bytes)\(""")


def _victim(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me\n")
    return victim


@pytest.mark.parametrize("link", ["symlink", "hardlink"])
def test_a_linked_report_is_replaced_and_the_target_kept(tmp_path, link):
    victim = _victim(tmp_path)
    out = tmp_path / "out" / "check.json"
    out.parent.mkdir()
    (os.symlink if link == "symlink" else os.link)(victim, out)
    report.write_text(str(out), "new\n")
    assert victim.read_text() == "keep me\n"
    info = os.lstat(out)
    assert (os.path.islink(out), info.st_nlink, out.read_text()) == (False, 1, "new\n")


def test_replacing_hands_a_temp_path_with_the_same_extension_and_leaves_no_temp_on_error(tmp_path):
    out = tmp_path / "view.glb"
    with report.replacing(str(out)) as tmp:
        assert (os.path.dirname(tmp), os.path.splitext(tmp)[1], os.path.exists(tmp)) == (str(tmp_path), ".glb", False)
        with open(tmp, "wb") as f:
            f.write(b"glb")
    assert out.read_bytes() == b"glb"
    with pytest.raises(RuntimeError):
        with report.replacing(str(out)) as tmp:
            open(tmp, "wb").close()
            raise RuntimeError("the external writer failed")
    assert (sorted(os.listdir(tmp_path)), out.read_bytes()) == (["view.glb"], b"glb")


def test_a_linked_output_folder_is_refused_and_nothing_in_it_is_touched(tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "step-1.png").write_bytes(b"keep")
    os.symlink(real, tmp_path / "guide")
    with pytest.raises(OSError, match="symlink"):
        report.folder(str(tmp_path / "guide"))
    assert os.listdir(real) == ["step-1.png"]
    report.folder(str(tmp_path / "fresh"))
    assert os.path.isdir(tmp_path / "fresh")


def test_check_replaces_a_linked_check_json(tmp_path):
    folder = tmp_path / "box"
    subprocess.run(["cp", "-r", os.path.join(ROOT, "examples", "openscad-box", "after"), str(folder)], check=True)
    victim = _victim(tmp_path)
    (folder / "check.json").unlink(missing_ok=True)
    os.symlink(victim, folder / "check.json")
    subprocess.run([sys.executable, "-B", "-m", "print_engineer", "check", str(folder)], capture_output=True,
                   env=dict(os.environ, ENG_VIEW="0"), cwd=ROOT)
    assert victim.read_text() == "keep me\n"
    assert not os.path.islink(folder / "check.json") and "status" in json.loads((folder / "check.json").read_text())


def test_no_listed_site_writes_with_plain_open_or_write_text():
    assert PLAIN_WRITE.search('    with open(os.path.join(folder, "check.json"), "w", encoding="utf-8") as f:')
    assert PLAIN_WRITE.search('    with open(out, "wb") as f:')
    assert PLAIN_WRITE.search('    (out / "a.json").write_text(x)') and not PLAIN_WRITE.search('report.write_text(p, x)')
    found = []
    for name in SITES:
        with open(os.path.join(ROOT, "print_engineer", name), encoding="utf-8") as f:
            found += [f"{name}:{n} {line.strip()}" for n, line in enumerate(f, 1) if PLAIN_WRITE.search(line)
                      and "# report: temp dir" not in line]
    assert found == []


def test_f2r3_a_link_dotdot_folder_is_resolved_as_the_os_does(tmp_path):
    """Review 3 F2: probe link/../design reads chosen/design, so it must write there, never into ./design."""
    (tmp_path / "chosen" / "nested").mkdir(parents=True)
    (tmp_path / "chosen" / "design").mkdir()
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "probe.json").write_text("keep me\n")
    os.symlink(tmp_path / "chosen" / "nested", tmp_path / "link")
    report.write_text(str(tmp_path / "link" / ".." / "design" / "probe.json"), "new\n")
    assert (tmp_path / "design" / "probe.json").read_text() == "keep me\n"
    assert (tmp_path / "chosen" / "design" / "probe.json").read_text() == "new\n"


def test_f2r3_probe_cli_writes_into_the_folder_it_read(tmp_path):
    (tmp_path / "chosen" / "nested").mkdir(parents=True)
    (tmp_path / "chosen" / "design").mkdir()
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "probe.json").write_text("keep me\n")
    os.symlink(tmp_path / "chosen" / "nested", tmp_path / "link")
    subprocess.run([sys.executable, "-B", "-m", "print_engineer", "probe", str(tmp_path / "link" / ".." / "design")],
                   capture_output=True, cwd=ROOT)
    assert (tmp_path / "design" / "probe.json").read_text() == "keep me\n"
    assert (tmp_path / "chosen" / "design" / "probe.json").exists()


def test_f2r3_check_cli_writes_into_the_folder_it_read(tmp_path):
    (tmp_path / "chosen" / "nested").mkdir(parents=True)
    subprocess.run(["cp", "-r", os.path.join(ROOT, "examples", "openscad-box", "after"), str(tmp_path / "chosen" / "design")],
                   check=True)
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "check.json").write_text("keep me\n")
    os.symlink(tmp_path / "chosen" / "nested", tmp_path / "link")
    (tmp_path / "chosen" / "design" / "check.json").unlink(missing_ok=True)
    subprocess.run([sys.executable, "-B", "-m", "print_engineer", "check", str(tmp_path / "link" / ".." / "design")],
                   capture_output=True, env=dict(os.environ, ENG_VIEW="0"), cwd=ROOT)
    assert (tmp_path / "design" / "check.json").read_text() == "keep me\n"
    assert (tmp_path / "chosen" / "design" / "check.json").exists()
