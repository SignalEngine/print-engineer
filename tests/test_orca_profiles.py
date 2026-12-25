from print_engineer import orca


def test_open_packed_and_broken_profiles(tmp_path):
    assert "ORCA_PROFILES" in orca.problem("orca", tmp_path)
    (tmp_path / "BBL").mkdir()
    assert "not complete" in orca.problem("orca", tmp_path)
    (tmp_path / "BBL.opc").write_bytes(b"x")
    assert orca.problem("orca", tmp_path) == orca.PACKED
    (tmp_path / "BBL" / "machine").mkdir()
    assert orca.problem("orca", tmp_path) is None
