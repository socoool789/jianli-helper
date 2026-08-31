from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path

import pytest

from app.db import (
    InvalidStateTransitionError,
    LockedRecordError,
    RecordNotFoundError,
    RevisionConflictError,
    SCHEMA_VERSION,
    WorkbenchStore,
)
from app.db.schema import V1_STATEMENTS
from app.domain import StrategyState, TaskState


def make_profile_with_material(store: WorkbenchStore):
    profile = store.create_profile(
        {"name": "测试用户", "email": "user@example.invalid"},
        raw_source_text="测试用户使用 Python 完成订单接口。",
    )
    material = store.create_material(
        profile.profile_id,
        "project",
        "订单接口",
        {
            "facts": [
                {
                    "fact_id": "fact-order",
                    "text": "使用 Python 完成订单接口",
                    "evidence_ids": ["evidence-order"],
                }
            ],
            "evidence": [
                {
                    "evidence_id": "evidence-order",
                    "source_excerpt": "使用 Python 完成订单接口",
                }
            ],
        },
    )
    return store.get_profile(profile.profile_id), material


def make_resume_graph(store: WorkbenchStore):
    profile, material = make_profile_with_material(store)
    job = store.create_target_job(
        profile.profile_id,
        "示例公司招聘 Python 后端工程师",
        company="示例公司",
        role="Python 后端工程师",
    )
    analysis = store.create_job_analysis(
        job.target_job_id,
        profile.revision,
        {"core_requirements": ["Python"], "gaps": []},
    )
    strategy = store.create_resume_strategy(
        job.target_job_id,
        analysis.analysis_id,
        {"focus": "后端交付", "selected_material_ids": [material.material_id]},
        state="confirmed",
    )
    resume = store.create_resume(
        profile.profile_id,
        job.target_job_id,
        "Python 后端 - 示例公司",
        strategy_id=strategy.strategy_id,
        section_order=["projects"],
    )
    section = store.create_resume_section(
        resume.resume_id,
        "projects",
        "项目经历",
    )
    parent = store.create_resume_block(
        resume.resume_id,
        section.section_id,
        "record",
        {"title": "订单接口"},
        source_material_ids=[material.material_id],
    )
    child = store.create_resume_block(
        resume.resume_id,
        section.section_id,
        "bullet",
        {"text": "使用 Python 完成订单接口。"},
        parent_block_id=parent.block_id,
        source_material_ids=[material.material_id],
        source_fact_ids=["fact-order"],
        source_evidence_ids=["evidence-order"],
    )
    return profile, material, job, analysis, strategy, resume, section, parent, child


def test_schema_wal_foreign_keys_and_restart_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "resume-workbench.db"
    store = WorkbenchStore(path)
    assert store.schema_version() == SCHEMA_VERSION

    with store.database.connection() as connection:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].casefold() == "wal"
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    assert {
        "profiles",
        "materials",
        "target_jobs",
        "job_analyses",
        "resume_strategies",
        "resumes",
        "resume_sections",
        "resume_blocks",
        "resume_versions",
        "ai_tasks",
        "ai_artifacts",
        "workspace_settings",
    }.issubset(tables)

    saved_settings = store.save_workspace_settings(
        output_dir=tmp_path / "exports",
        target_pages=2,
        preview_scale=0.68,
    )
    assert saved_settings["output_dir"] == str(tmp_path / "exports")
    assert saved_settings["target_pages"] == 2
    assert saved_settings["preview_scale"] == pytest.approx(0.68)

    profile, material = make_profile_with_material(store)
    uuid.UUID(profile.profile_id)
    uuid.UUID(material.material_id)
    assert profile.revision == 2
    assert material.payload["facts"][0]["fact_id"] == "fact-order"

    restarted = WorkbenchStore(path)
    assert restarted.get_profile(profile.profile_id).basic_info["name"] == "测试用户"
    assert restarted.list_materials(profile.profile_id)[0].material_id == material.material_id
    assert restarted.get_workspace_settings() == saved_settings


def test_schema_v1_database_migrates_to_workspace_settings(tmp_path: Path) -> None:
    path = tmp_path / "v1.db"
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        for statement in V1_STATEMENTS:
            connection.execute(statement)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (1, '2026-01-01T00:00:00Z')"
        )
        connection.execute("PRAGMA user_version = 1")

    migrated = WorkbenchStore(path)
    assert migrated.schema_version() == SCHEMA_VERSION
    assert migrated.get_workspace_settings() is None
    with migrated.database.connection() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'workspace_settings'"
        ).fetchone() is not None


def test_profile_material_revision_and_strategy_staleness(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    profile, material = make_profile_with_material(store)
    job = store.create_target_job(profile.profile_id, "Python 后端 JD")
    analysis = store.create_job_analysis(
        job.target_job_id,
        profile.revision,
        {"keywords": ["Python"]},
    )
    strategy = store.create_resume_strategy(
        job.target_job_id,
        analysis.analysis_id,
        {"focus": "Python"},
        state=StrategyState.CONFIRMED,
    )

    updated = store.update_material(
        material.material_id,
        expected_revision=material.revision,
        payload={"facts": [], "evidence": []},
    )
    assert updated.revision == 2
    current_profile = store.get_profile(profile.profile_id)
    assert current_profile.revision == profile.revision + 1
    stale = store.get_resume_strategy(strategy.strategy_id)
    assert stale.state == StrategyState.STALE
    assert store.get_job_analysis(analysis.analysis_id).stale is True
    assert store.latest_current_job_analysis(job.target_job_id) is None

    with pytest.raises(RevisionConflictError):
        store.create_job_analysis(
            job.target_job_id,
            profile.revision,
            {"keywords": []},
        )
    with pytest.raises(RevisionConflictError):
        store.update_profile(
            profile.profile_id,
            expected_revision=profile.revision,
            basic_info={"name": "过期写入"},
        )


def test_job_edit_invalidates_analysis_before_new_strategy(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    profile, _material = make_profile_with_material(store)
    job = store.create_target_job(profile.profile_id, "第一版 JD")
    analysis = store.create_job_analysis(
        job.target_job_id,
        profile.revision,
        {"keywords": ["Python"]},
    )
    changed_job = store.update_target_job(
        job.target_job_id,
        expected_revision=job.revision,
        jd_text="第二版 JD",
    )
    assert changed_job.revision == 2
    assert store.get_job_analysis(analysis.analysis_id).stale is True
    with pytest.raises((RevisionConflictError, InvalidStateTransitionError)):
        store.create_resume_strategy(
            job.target_job_id,
            analysis.analysis_id,
            {"focus": "过期分析"},
        )

    current_analysis = store.create_job_analysis(
        changed_job.target_job_id,
        profile.revision,
        {"keywords": ["FastAPI"]},
    )
    strategy = store.create_resume_strategy(
        changed_job.target_job_id,
        current_analysis.analysis_id,
        {"focus": "当前分析"},
    )
    with pytest.raises(InvalidStateTransitionError):
        store.create_resume(
            profile.profile_id,
            changed_job.target_job_id,
            "不能使用未确认策略",
            strategy_id=strategy.strategy_id,
        )
    confirmed = store.set_resume_strategy_state(
        strategy.strategy_id,
        StrategyState.CONFIRMED,
        expected_revision=strategy.revision,
    )
    assert store.create_resume(
        profile.profile_id,
        changed_job.target_job_id,
        "已确认策略",
        strategy_id=confirmed.strategy_id,
    ).strategy_id == confirmed.strategy_id


def test_locked_blocks_sections_and_cross_profile_sources_are_protected(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    *_, resume, section, _parent, child = make_resume_graph(store)

    locked = store.set_resume_block_lock(
        child.block_id,
        True,
        expected_revision=child.revision,
    )
    with pytest.raises(LockedRecordError):
        store.update_resume_block(
            locked.block_id,
            expected_revision=locked.revision,
            content={"text": "不应覆盖"},
        )

    unlocked = store.set_resume_block_lock(
        locked.block_id,
        False,
        expected_revision=locked.revision,
    )
    changed = store.update_resume_block(
        unlocked.block_id,
        expected_revision=unlocked.revision,
        content={"text": "用户手动编辑"},
    )
    assert changed.content["text"] == "用户手动编辑"

    other_profile, other_material = make_profile_with_material(store)
    assert other_profile.profile_id != resume.profile_id
    with pytest.raises(ValueError, match="does not belong"):
        store.create_resume_block(
            resume.resume_id,
            section.section_id,
            "bullet",
            {"text": "跨档案引用"},
            source_material_ids=[other_material.material_id],
        )

    current_section = store.get_resume_section(section.section_id)
    store.set_resume_section_lock(
        current_section.section_id,
        True,
        expected_revision=current_section.revision,
    )
    with pytest.raises(LockedRecordError):
        store.update_resume_block(
            changed.block_id,
            expected_revision=changed.revision,
            content={"text": "仍不应覆盖"},
        )


def test_version_snapshot_restore_preserves_content_hierarchy_and_locks(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    *_, resume, section, parent, child = make_resume_graph(store)

    target_child = store.update_resume_block(
        child.block_id,
        expected_revision=child.revision,
        content={"text": "应恢复的第一版内容", "visible": False},
        order_index=7,
    )
    target_section = store.update_resume_section(
        section.section_id,
        expected_revision=section.revision,
        title="目标快照项目",
        order_index=4,
        visible=False,
    )
    target_child = store.set_resume_block_lock(
        target_child.block_id,
        True,
        expected_revision=target_child.revision,
    )
    version = store.create_resume_version(resume.resume_id, "示例公司 v1")
    assert version.version_no == 1
    assert version.snapshot["blocks"][1]["locked"] is True
    assert version.snapshot["blocks"][1]["order_index"] == 7
    assert version.snapshot["sections"][0]["visible"] is False

    current_child = store.set_resume_block_lock(
        target_child.block_id,
        False,
        expected_revision=target_child.revision,
    )
    current_child = store.update_resume_block(
        current_child.block_id,
        expected_revision=current_child.revision,
        content={"text": "第二版内容"},
        order_index=1,
    )
    current_child = store.set_resume_block_lock(
        current_child.block_id,
        True,
        expected_revision=current_child.revision,
    )
    current_section = store.update_resume_section(
        target_section.section_id,
        expected_revision=target_section.revision,
        title="当前锁定项目",
        order_index=0,
        visible=True,
    )
    store.set_resume_section_lock(
        current_section.section_id,
        True,
        expected_revision=current_section.revision,
    )
    before_restore = store.get_resume(resume.resume_id)
    restored = store.restore_resume_version(
        resume.resume_id,
        version.version_id,
        expected_revision=before_restore.revision,
    )
    assert restored.revision == before_restore.revision + 1

    blocks = store.list_resume_blocks(resume.resume_id)
    restored_parent = next(item for item in blocks if item.block_type == "record")
    restored_child = next(item for item in blocks if item.block_type == "bullet")
    assert restored_parent.block_id != parent.block_id
    assert restored_child.parent_block_id == restored_parent.block_id
    assert restored_child.content == {"text": "应恢复的第一版内容", "visible": False}
    assert restored_child.order_index == 7
    assert restored_child.locked is True
    restored_section = store.list_resume_sections(resume.resume_id)[0]
    assert restored_section.title == "目标快照项目"
    assert restored_section.order_index == 4
    assert restored_section.visible is False
    assert restored_section.locked is False
    assert len(store.list_resume_versions(resume.resume_id)) == 2

    backup = store.list_resume_versions(resume.resume_id)[0]
    assert backup.label.startswith("恢复前自动备份")
    assert any(item["locked"] is True for item in backup.snapshot["sections"])
    assert any(item["locked"] is True for item in backup.snapshot["blocks"])

    with pytest.raises(LockedRecordError):
        store.update_resume_block(
            restored_child.block_id,
            expected_revision=restored_child.revision,
            content={"text": "锁定后不允许覆盖"},
        )


def test_invalid_restore_rolls_back_backup_and_content_atomically(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    *_, resume, _section, _parent, child = make_resume_graph(store)
    version = store.create_resume_version(resume.resume_id, "待损坏版本")
    changed = store.update_resume_block(
        child.block_id,
        expected_revision=child.revision,
        content={"text": "事务外应保留的内容"},
    )
    before = store.get_resume(resume.resume_id)
    with store.database.transaction() as connection:
        connection.execute(
            "UPDATE resume_versions SET snapshot_json = ? WHERE version_id = ?",
            ('{"invalid":true}', version.version_id),
        )

    with pytest.raises(ValueError, match="snapshot is invalid"):
        store.restore_resume_version(
            resume.resume_id,
            version.version_id,
            expected_revision=before.revision,
        )
    assert store.get_resume(resume.resume_id).revision == before.revision
    assert store.get_resume_block(changed.block_id).content["text"] == "事务外应保留的内容"
    assert len(store.list_resume_versions(resume.resume_id)) == 1


def test_ai_task_state_machine_and_artifact_ownership(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    *_, resume, _section, _parent, _child = make_resume_graph(store)
    task = store.create_ai_task(
        "jd_analysis",
        "target_job",
        resource_id=resume.target_job_id,
        base_revision=1,
        metadata={"prompt_name": "jd_analysis"},
    )
    assert task.state == TaskState.QUEUED
    running = store.update_ai_task(
        task.task_id,
        expected_revision=task.revision,
        state=TaskState.RUNNING,
        progress=10,
    )
    assert running.attempt_count == 1
    assert running.started_at is not None

    with pytest.raises(RevisionConflictError):
        store.update_ai_task(
            task.task_id,
            expected_revision=task.revision,
            state=TaskState.FAILED,
        )

    completed = store.update_ai_task(
        running.task_id,
        expected_revision=running.revision,
        state=TaskState.COMPLETED,
        result_resource_id="analysis-result",
    )
    assert completed.progress == 100
    assert completed.finished_at is not None
    with pytest.raises(InvalidStateTransitionError):
        store.update_ai_task(
            completed.task_id,
            expected_revision=completed.revision,
            state=TaskState.RUNNING,
        )

    interrupted = store.create_ai_task("block_rewrite", "resume", resource_id=resume.resume_id)
    assert store.mark_interrupted_ai_tasks() == 1
    assert store.get_ai_task(interrupted.task_id).error_code == "SERVICE_RESTARTED"

    version = store.create_resume_version(resume.resume_id, "导出版")
    artifact = store.create_ai_artifact(
        resume.resume_id,
        "docx",
        tmp_path / "resume.docx",
        version_id=version.version_id,
        page_count=1,
        checksum_sha256="0" * 64,
    )
    assert store.get_ai_artifact(artifact.artifact_id).kind.value == "docx"
    assert store.list_ai_artifacts(resume.resume_id)[0].version_id == version.version_id


def test_missing_foreign_records_are_actionable(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    with pytest.raises(RecordNotFoundError):
        store.create_target_job("missing-profile", "Python JD")
    with pytest.raises(RecordNotFoundError):
        store.get_resume("missing-resume")

    with sqlite3.connect(store.path) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_target_job_delete_cascades_resume_graph_and_artifacts(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "store.db")
    _, _, job, analysis, strategy, resume, _section, _parent, _child = make_resume_graph(store)
    version = store.create_resume_version(resume.resume_id, "删除前")
    artifact = store.create_ai_artifact(
        resume.resume_id,
        "pdf",
        tmp_path / "resume.pdf",
        version_id=version.version_id,
    )

    store.delete_target_job(job.target_job_id, expected_revision=job.revision)
    for getter, record_id in (
        (store.get_job_analysis, analysis.analysis_id),
        (store.get_resume_strategy, strategy.strategy_id),
        (store.get_resume, resume.resume_id),
        (store.get_resume_version, version.version_id),
        (store.get_ai_artifact, artifact.artifact_id),
    ):
        with pytest.raises(RecordNotFoundError):
            getter(record_id)

    with store.database.connection() as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
