"""Printer lookup rules that need no slicer installed."""
import json
import zipfile

import pytest


def test_shared_bare_name_is_refused_and_string_filament_is_read_whole(tmp_path, monkeypatch):
    from print_engineer import printer_catalog, printers, slice_gate
    two = [{"id": f"{b}-mk1", "name": "MK1", "brand": b, "machine": "m", "process": "p", "filament": "f"} for b in ("a", "b")]
    monkeypatch.setattr(printer_catalog, "build", lambda *a, **k: two)
    with pytest.raises(printers.SetupError, match="matches several"):
        printers._from_catalog("MK1")
    assert printers._from_catalog("b-mk1")[0].endswith("m")
    monkeypatch.setattr(slice_gate, "resolve_profile", lambda path: {})
    project = tmp_path / "p.3mf"
    with zipfile.ZipFile(project, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps(
            {"printer_settings_id": "M", "print_settings_id": "P", "filament_settings_id": "Generic PLA"}))
    assert printers._from_project(str(project), str(tmp_path))[1] == "M / P / Generic PLA"
