"""A phone-picked folder is stored under the profile workspace."""

from pathlib import Path

import pytest
from api.routers.voice_live import phone_workspace_file
from fastapi import HTTPException


def test_phone_folder_stays_under_profile_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.profile.names.profile_dir_for_name",
        lambda name: tmp_path / name,
    )
    root, target = phone_workspace_file("dialogue", "Чертежи", "src/main.py")
    base = (tmp_path / "dialogue" / "workspace" / "phone").resolve()
    assert root == base / "Чертежи"
    assert target == root / "src" / "main.py"
    assert base in target.parents


def test_phone_folder_rejects_parent_segments(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.profile.names.profile_dir_for_name",
        lambda name: tmp_path / name,
    )
    with pytest.raises(HTTPException):
        phone_workspace_file("dialogue", "job", "../secrets.txt")
    with pytest.raises(HTTPException):
        phone_workspace_file("dialogue", "job", "notes\\..\\secrets.txt")
    with pytest.raises(HTTPException):
        phone_workspace_file("dialogue", "job", "/etc/passwd")


def test_phone_folder_init_is_the_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.profile.names.profile_dir_for_name",
        lambda name: tmp_path / name,
    )
    root, target = phone_workspace_file("dialogue", "job", "")
    assert target == root
    assert isinstance(root, Path)
