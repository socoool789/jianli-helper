from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.errors import AppError
from services.experience_cache import ExperienceCache
from services.file_service import reserve_output_pair, sanitize_component
from services.settings_store import SettingsStore


def test_experience_cache_survives_new_instance(tmp_path: Path) -> None:
    path = tmp_path / "data" / "candidate_experience.txt"
    ExperienceCache(path).save("参与支付项目\n使用 Python")
    assert ExperienceCache(path).load() == "参与支付项目\n使用 Python"


def test_experience_cache_rejects_empty(tmp_path: Path) -> None:
    with pytest.raises(AppError) as caught:
        ExperienceCache(tmp_path / "experience.txt").save("  ")
    assert caught.value.code == "EXPERIENCE_EMPTY"


def test_settings_store_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    target = tmp_path / "我的简历"
    store.save_output_dir(target)
    assert SettingsStore(store.path).load_output_dir() == str(target)


def test_invalid_settings_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("not json", encoding="utf-8")
    assert SettingsStore(path).load_output_dir() is None


def test_settings_write_failure_is_actionable(tmp_path: Path) -> None:
    blocked_parent = tmp_path / "not-a-directory"
    blocked_parent.write_text("file", encoding="utf-8")
    with pytest.raises(AppError) as caught:
        SettingsStore(blocked_parent / "settings.json").save_output_dir(tmp_path)
    assert caught.value.code == "SETTINGS_WRITE_FAILED"


def test_windows_filename_sanitization() -> None:
    assert sanitize_component('A<公司>:"', "公司") == "A_公司"
    assert sanitize_component("CON", "岗位") == "_CON"


@pytest.mark.skipif(__import__("os").name != "nt", reason="Windows path policy")
def test_unc_output_path_is_rejected_without_network_access() -> None:
    from services.file_service import ensure_output_dir

    with pytest.raises(AppError) as caught:
        ensure_output_dir(Path(r"\\unreachable.invalid\resume"))
    assert caught.value.code == "OUTPUT_DIR_INVALID"


def test_output_collision_is_never_overwritten(tmp_path: Path) -> None:
    first = reserve_output_pair(
        tmp_path,
        company="示例公司",
        role="Python 开发",
        generated_on=date(2026, 8, 27),
    )
    temporary = tmp_path / "first.tmp"
    temporary.write_bytes(b"docx-one")
    with first:
        first.commit_docx(temporary)
        first.release_pdf_placeholder()

    second = reserve_output_pair(
        tmp_path,
        company="示例公司",
        role="Python 开发",
        generated_on=date(2026, 8, 27),
    )
    assert second.docx_path.name == "示例公司_Python 开发_20260827_2.docx"
    with second:
        pass
    assert first.docx_path.read_bytes() == b"docx-one"
