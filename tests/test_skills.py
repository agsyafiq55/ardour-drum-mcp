"""Keep the repo's Claude Code skills consistent: frontmatter, and links to reference files."""

import re
from pathlib import Path

import pytest

from ardour_drum_mcp.patterns.library import PatternLibrary

SKILLS_DIR = Path(__file__).resolve().parent.parent / ".claude" / "skills"
SKILLS = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir()) if SKILLS_DIR.is_dir() else []


def frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert match, "SKILL.md must start with a --- frontmatter block"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def test_skills_exist():
    assert {p.name for p in SKILLS} >= {"drum-arrangement", "metal-mixing"}


@pytest.mark.parametrize("skill", SKILLS, ids=[p.name for p in SKILLS])
def test_skill_frontmatter(skill: Path):
    fields = frontmatter((skill / "SKILL.md").read_text())
    assert fields.get("name") == skill.name
    assert 50 <= len(fields.get("description", "")) <= 1024


@pytest.mark.parametrize("skill", SKILLS, ids=[p.name for p in SKILLS])
def test_skill_references_are_linked_both_ways(skill: Path):
    text = (skill / "SKILL.md").read_text()
    linked = set(re.findall(r"`(references/[\w./-]+\.md)`", text))
    present = {f"references/{p.name}" for p in (skill / "references").glob("*.md")}
    assert linked - present == set(), "SKILL.md links to missing files"
    assert present - linked == set(), "reference files SKILL.md never mentions"


def test_pattern_ids_in_drum_skill_exist():
    """Every backticked snake_case name in styles.md must be a style, pattern id or tool.

    Short suffixes written after a full id (`_crash`, `_34`) are skipped.
    """
    lib = PatternLibrary(dirs=[])
    tools = {"song_overview", "list_patterns", "get_pattern", "generate_drums"}
    known = {g.id for g in lib.list(kind=None)} | set(lib.styles()) | tools
    text = (SKILLS_DIR / "drum-arrangement" / "references" / "styles.md").read_text()
    names = set(re.findall(r"`([a-z][a-z0-9]*_[a-z0-9_]+)`", text))
    assert names - known == set()
