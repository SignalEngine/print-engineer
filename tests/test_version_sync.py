"""Every place that states the release version says the same as pyproject.toml."""
import json, re, tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_versions_match():
    want = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    init = re.search(r'__version__ = "([^"]+)"', (ROOT / "print_engineer/__init__.py").read_text()).group(1)
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())["version"]
    skill = re.search(r"^Written for print-engineer (\S+)\.", (ROOT / "skills/print-engineer/SKILL.md").read_text(), re.M).group(1)
    changelog = re.search(r"^## (\S+) \(", (ROOT / "CHANGELOG.md").read_text(), re.M).group(1)
    assert {"__init__": init, "plugin.json": plugin, "SKILL.md": skill, "CHANGELOG": changelog} == dict.fromkeys(
        ["__init__", "plugin.json", "SKILL.md", "CHANGELOG"], want)
