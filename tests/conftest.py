import collections
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["PYTHONPATH"] = ROOT + os.pathsep * bool(os.environ.get("PYTHONPATH")) + os.environ.get("PYTHONPATH", "")
os.environ["PRINT_ENGINEER_FITS"] = os.path.join(ROOT, ".no-such-fit-file.json")      # tests never read a real user file
os.environ.setdefault("ENG_VIEW", "0")      # no viewer server from a test

# printed only when the named test that proves the gate passed: a skip must never look like a pass
GATE_MARKS = {"printer gate ran": ("test_printer.py::test_prusa_catalog_printer_slices",
                                         "test_printer.py::test_saved_project_3mf_slices_with_its_own_bed_and_settings"),
              "orient gate ran": ("test_orient.py::test_l_bracket_prints_base_down",),
              "solidcraft gate ran": (
                  "test_solidcraft_drawing.py::test_solidcraft_matches_build123d_and_passes_check",
                  "test_solidcraft_drawing.py::test_solidcraft_and_build123d_are_printable",
              )}


def pytest_terminal_summary(terminalreporter):
    skipped = terminalreporter.stats.get("skipped", [])
    terminalreporter.write_line(f"skipped tests: {len(skipped)}")
    reasons = collections.Counter(r.longrepr[2] if isinstance(r.longrepr, tuple) else str(r.longrepr) for r in skipped)
    for reason, count in sorted(reasons.items()):
        terminalreporter.write_line(f"  {count} x {reason}")
    passed = {os.path.basename(r.nodeid.split("[")[0]) for r in terminalreporter.stats.get("passed", [])}
    for mark, tests in GATE_MARKS.items():
        if set(tests) <= passed:
            terminalreporter.write_line(mark)
