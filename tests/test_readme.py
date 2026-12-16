"""README v2 rules: Tailscale only in the server section, credits filled, the fit table matches fits.ROWS."""
import re
from pathlib import Path

from print_engineer import fits

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
SERVER = "## Running on a server with no screen"


def tailscale_outside_server(readme):
    """Lines that mention Tailscale (any case) whose nearest `## ` heading above is not the server section."""
    out, heading = [], ""
    for number, line in enumerate(readme.splitlines(), 1):
        if line.startswith("## "):
            heading = line.strip()
        elif "tailscale" in line.lower() and heading != SERVER:
            out.append(number)
    return out


def test_tailscale_only_in_the_server_section():
    assert SERVER in README.splitlines()
    assert "tailscale" in README.lower()
    assert tailscale_outside_server(README) == []


def test_a_tailscale_line_in_install_is_found():
    planted = README.replace("### Minimum\n", "### Minimum\n\nInstall Tailscale first.\n", 1)
    assert planted != README and tailscale_outside_server(planted)


def unfilled(readme):
    return "To be filled" in readme


def test_credits_are_filled():
    assert "## Credits" in README and not unfilled(README)


def test_the_placeholder_is_found():
    assert unfilled(README.replace("## Credits\n", "## Credits\n\nTo be filled in before release.\n", 1))


def fit_table(readme):
    """The README fit table as [(kind, material, gap, source)]."""
    block = readme.split("| Joint | Material | Gap per side (mm) | Source |", 1)[1].split("\n\n", 1)[0]
    return [tuple(c.strip() for c in line.strip("|").split("|")) for line in block.splitlines()[2:]]


def expected_fit_table():
    return [(r.kind, r.material, str(r.gap), r.source) for r in fits.ROWS if r.kind != "printer-error"]


def test_the_fit_table_matches_fits_rows():
    assert fit_table(README) == expected_fit_table()


def test_a_changed_fit_row_is_found():
    changed = re.sub(r"\| slide \| PLA \| 0\.3 \|", "| slide | PLA | 0.25 |", README, count=1)
    assert changed != README and fit_table(changed) != expected_fit_table()


def test_readme_documents_research_and_user_bought_command():
    assert "Big or new requests need research before drawing" in README
    assert "print-engineer bought add <name> --size X Y Z --source {datasheet,step,caliper} --ref <text>" in README
