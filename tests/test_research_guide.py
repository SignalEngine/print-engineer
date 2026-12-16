"""The public research guide keeps every build 1b decision visible."""
from pathlib import Path
import re
import math

ROOT = Path(__file__).resolve().parents[1]
SKILL = (ROOT / "skills/print-engineer/SKILL.md").read_text()
GUIDE = (ROOT / "skills/print-engineer/references/research.md").read_text()

# Phrases below map one-to-one to B16 rules in the build 1b plan.
RULES = [
    "at least five proven designs", "link", "How it works", "Copy / avoid",
    "2-3 approaches", "let the user choose", "datasheet or STEP model",
    "Never guess a size", "source of every input", "Use the lower figure",
    "Test piece first", "at least three people", "KNOW", "INFER",
    "two rounds", "2-3 queries that look for an opposing view",
    "If `/last30days` is installed",
]


def test_every_build_1b_rule_is_in_both_guides():
    combined = SKILL + "\n" + GUIDE
    for phrase in RULES:
        assert phrase.lower() in combined.lower(), f"missing S8 rule phrase: {phrase}"


def test_sg90_example_recomputes_to_printed_answer():
    match = re.search(r"(\d+(?:\.\d+)?) kg × (\d+(?:\.\d+)?) cm = (\d+(?:\.\d+)?) kg·cm.*?`(\d+(?:\.\d+)?) / (\d+(?:\.\d+)?) = (\d+(?:\.\d+)?)×`", GUIDE)
    assert match, "worked torque sum not found"
    mass, arm, needed, torque, denominator, margin = map(float, match.groups())
    assert mass * arm == needed == denominator
    assert math.isclose(torque / needed, margin) and margin == 3.0


def test_skill_routes_big_requests_to_research_and_allows_simple_skip():
    assert "Before drawing a new mechanism" in SKILL
    assert "Small, simple requests skip this step." in SKILL
