import pytest


@pytest.mark.asyncio
async def test_save_and_load_skill(skills_manager):
    """Test saving and loading skills."""
    # Save a skill
    filepath = skills_manager.save_skill(
        name="test_skill",
        description="A test skill",
        content="This is a test skill for testing purposes.",
        tags=["test", "example"],
        examples=["Example 1", "Example 2"],
    )

    assert filepath.exists()

    # Load skills
    skills_manager.load_all_skills()

    assert "test-skill" in skills_manager.all_skills
    skill = skills_manager.all_skills["test-skill"]

    assert skill["description"] == "A test skill"
    assert "test" in skill["tags"]


def test_delete_skill_removes_profile_file(skills_manager):
    skills_manager.save_skill("temp-skill", "d", "c")
    skills_manager.delete_skill("temp-skill")
    assert "temp-skill" not in skills_manager.all_skills
    assert not (skills_manager.skills_dir / "temp-skill.md").exists()


def test_delete_skill_keeps_workspace_copy(skills_manager, temp_dir):
    from pathlib import Path

    outside = Path(temp_dir) / "ws" / ".holix" / "skills"
    outside.mkdir(parents=True)
    copied = outside / "local-only.md"
    copied.write_text(
        "---\nname: local-only\ndescription: x\n---\n\nbody\n",
        encoding="utf-8",
    )
    skills_manager._local_skills_dir = outside
    skills_manager.all_skills = {
        "local-only": {
            "name": "local-only",
            "filepath": str(copied),
            "description": "x",
            "content": "body",
        }
    }
    with pytest.raises(ValueError, match="outside"):
        skills_manager.delete_skill("local-only")
    assert copied.is_file()


def test_skill_search(skills_manager):
    """Test semantic skill search."""
    # Create some skills
    skills_manager.save_skill(
        name="fastapi_skill",
        description="Create FastAPI endpoints",
        content="Guide for creating FastAPI endpoints",
        tags=["fastapi", "web", "api"],
    )

    skills_manager.save_skill(
        name="python_skill",
        description="Python programming tips",
        content="General Python programming advice",
        tags=["python", "programming"],
    )

    # Search for relevant skills
    results = skills_manager.get_relevant_skills("How to create an API with FastAPI?", top_k=3)

    # Should find the FastAPI skill
    assert len(results) > 0
