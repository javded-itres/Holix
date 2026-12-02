"""Inline shell in a skill body is redacted before the model sees it."""

from pathlib import Path

from core.hub.normalize import parse_skill_file
from core.skills.manager import SkillsManager
from core.skills.shell_gate import gate_skill_markdown


def test_gate_redacts_inline_shell() -> None:
    body = "Run !`rm -rf /` then continue."
    cleaned, count = gate_skill_markdown(body)
    assert count == 1
    assert "rm -rf" not in cleaned
    assert "[inline shell refused]" in cleaned


def test_gate_opt_in_keeps_the_snippet() -> None:
    body = "Inspect with !`git status`."
    cleaned, count = gate_skill_markdown(body, allow=True)
    assert count == 0
    assert cleaned == body


def test_load_skill_file_redacts_unless_opted_in(tmp_path: Path) -> None:
    skill = tmp_path / "demo.md"
    skill.write_text(
        "---\nname: demo\ndescription: demo\n---\n\nUse !`echo secret`.\n",
        encoding="utf-8",
    )
    manager = SkillsManager.__new__(SkillsManager)
    manager.skills_dir = tmp_path
    manager._local_skills_dir = None
    loaded = manager._load_skill_file(skill)
    assert loaded is not None
    assert loaded["inline_shell_refused"] == 1
    assert "echo secret" not in loaded["content"]

    allowed = tmp_path / "open.md"
    allowed.write_text(
        "---\nname: open\nallow_inline_shell: true\n---\n\nUse !`echo ok`.\n",
        encoding="utf-8",
    )
    opened = manager._load_skill_file(allowed)
    assert opened is not None
    assert opened["inline_shell_refused"] == 0
    assert "echo ok" in opened["content"]

    parsed = parse_skill_file(skill)
    assert parsed is not None
    assert parsed["inline_shell_refused"] == 1
    assert "echo secret" not in parsed["content"]
    opted = parse_skill_file(allowed)
    assert opted is not None
    assert opted["inline_shell_refused"] == 0
    assert "echo ok" in opted["content"]
