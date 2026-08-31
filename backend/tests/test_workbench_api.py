from __future__ import annotations

import time
import uuid
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.workflows.common import WorkflowResult
from app.config import AppSettings
from app.db.store import WorkbenchStore
from app.routes import create_app
from app.workbench.service import AIWorkflows, WorkbenchService


TERMINAL_TASK_STATES = {"completed", "failed", "cancelled", "stale"}


def _workflow_result(request_id: str | None, payload: dict[str, Any]) -> WorkflowResult:
    return WorkflowResult(
        request_id=request_id or str(uuid.uuid4()),
        entity_id=str(uuid.uuid4()),
        payload=payload,
        attempt_count=1,
    )


class FakeJDAnalysisWorkflow:
    def run(
        self,
        jd_text: str,
        candidate_materials: list[dict[str, Any]],
        *,
        request_id: str | None = None,
    ) -> WorkflowResult:
        assert "Python" in jd_text
        assert candidate_materials
        material = candidate_materials[0]
        return _workflow_result(
            request_id,
            {
                "summary": "岗位重视 Python 后端交付能力。",
                "core_requirements": [
                    {
                        "requirement_id": "requirement-python",
                        "text": "Python 后端开发",
                        "source_material_ids": [material["material_id"]],
                    }
                ],
                "preferred_requirements": [],
                "implicit_requirements": [],
                "matched_experiences": [],
                "gaps": [],
                "competency_weights": [],
            },
        )


class FakeProfileImportWorkflow:
    def __init__(self) -> None:
        self.payload: dict[str, Any] = {
            "basic_info": {},
            "materials": [],
            "warnings": [],
        }

    def run(self, source: str, *, request_id: str | None = None) -> WorkflowResult:
        assert source
        return _workflow_result(request_id, self.payload)


class FakeStrategyWorkflow:
    def run(
        self,
        analysis: dict[str, Any],
        candidate_materials: list[dict[str, Any]],
        *,
        request_id: str | None = None,
        **_: Any,
    ) -> WorkflowResult:
        assert analysis["summary"]
        material = candidate_materials[0]
        fact = material["facts"][0]
        return _workflow_result(
            request_id,
            {
                "focus_statement": "突出真实的 Python 项目经历。",
                "section_order": ["project"],
                "page_plan": {"target_pages": 1},
                "material_decisions": [
                    {
                        "source_material_ids": [material["material_id"]],
                        "fact_ids": [fact["fact_id"]],
                        "evidence_ids": [fact["evidence_id"]],
                        "decision": "include",
                    }
                ],
            },
        )


class FakeResumeGenerationWorkflow:
    def __init__(self) -> None:
        self.duplicate_block_id = False
        self.last_locked_blocks: list[dict[str, Any]] | None = None

    def run(
        self,
        analysis: dict[str, Any],
        confirmed_strategy: dict[str, Any],
        candidate_materials: list[dict[str, Any]],
        *,
        request_id: str | None = None,
        **options: Any,
    ) -> WorkflowResult:
        assert analysis["summary"]
        assert confirmed_strategy["status"] == "confirmed"
        self.last_locked_blocks = list(options.get("locked_blocks", []))
        material = candidate_materials[0]
        fact = material["facts"][0]
        block = {
            "block_id": str(uuid.uuid4()),
            "block_type": "bullet",
            # Reusing the source text makes the deterministic fact gate part of
            # this integration test, rather than bypassing it.
            "text": material["content"],
            "responsibility_level": "participated",
            "priority": 90,
            "source_material_ids": [material["material_id"]],
            "fact_ids": [fact["fact_id"]],
            "evidence_ids": [fact["evidence_id"]],
        }
        blocks = [block]
        if self.duplicate_block_id:
            blocks.append({**block})
        return _workflow_result(
            request_id,
            {
                "section_order": ["project"],
                "sections": [
                    {
                        "section_id": str(uuid.uuid4()),
                        "section_type": "project",
                        "title": "项目经历",
                        "blocks": blocks,
                    }
                ],
                "warnings": [],
            },
        )


class FakeBlockRewriteWorkflow:
    def __init__(self) -> None:
        self.pause = False
        self.started = Event()
        self.release = Event()

    def run(
        self,
        block: dict[str, Any],
        mode: str,
        candidate_materials: list[dict[str, Any]],
        *,
        request_id: str | None = None,
        **_: Any,
    ) -> WorkflowResult:
        assert mode == "alternate"
        assert candidate_materials
        if self.pause:
            self.started.set()
            if not self.release.wait(5):
                raise TimeoutError("test did not release rewrite workflow")
        return _workflow_result(
            request_id,
            {
                "text": "参与 Python 订单接口开发",
                "source_material_ids": block["source_material_ids"],
                "fact_ids": block["fact_ids"],
                "evidence_ids": block["evidence_ids"],
                "notes": ["仅返回候选表达，不直接覆盖用户内容"],
            },
        )


def _fake_workflows() -> AIWorkflows:
    return AIWorkflows(
        profile_import=FakeProfileImportWorkflow(),
        jd_analysis=FakeJDAnalysisWorkflow(),
        strategy=FakeStrategyWorkflow(),
        generation=FakeResumeGenerationWorkflow(),
        rewrite=FakeBlockRewriteWorkflow(),
        review=SimpleNamespace(),
    )


@pytest.fixture
def workbench_api(tmp_path: Path):
    settings = AppSettings.model_validate(
        {
            "generation": {
                "output_dir": str(tmp_path / "outputs"),
                "enable_pdf": False,
                "max_pending_jobs": 4,
            }
        }
    )
    store = WorkbenchStore(tmp_path / "workbench.db")
    workflows = _fake_workflows()
    workbench = WorkbenchService(store, settings, workflows=workflows)
    application = create_app(settings, workbench=workbench, store=store)

    with TestClient(application, base_url="http://127.0.0.1:8765") as client:
        client.headers.update({"X-Resume-Token": application.state.api_token})
        yield client, store


def test_settings_persist_in_sqlite_across_app_restart(tmp_path: Path) -> None:
    database_path = tmp_path / "settings.db"
    initial_settings = AppSettings.model_validate(
        {
            "generation": {
                "output_dir": str(tmp_path / "initial-outputs"),
                "target_pages": 1,
                "enable_pdf": False,
            }
        }
    )
    initial_store = WorkbenchStore(database_path)
    initial_workbench = WorkbenchService(
        initial_store,
        initial_settings,
        workflows=_fake_workflows(),
    )
    initial_app = create_app(
        initial_settings,
        workbench=initial_workbench,
        store=initial_store,
    )
    saved_output_dir = tmp_path / "saved-outputs"

    with TestClient(initial_app, base_url="http://127.0.0.1:8765") as client:
        client.headers.update({"X-Resume-Token": initial_app.state.api_token})
        defaults = client.get("/api/v1/settings")
        assert defaults.status_code == 200, defaults.text
        assert defaults.json() == {
            "output_dir": str(tmp_path / "initial-outputs"),
            "target_pages": 1,
            "preview_scale": pytest.approx(0.72),
        }

        updated = client.put(
            "/api/v1/settings",
            json={
                "output_dir": str(saved_output_dir),
                "target_pages": 2,
                "preview_scale": 0.8,
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json() == {
            "output_dir": str(saved_output_dir),
            "target_pages": 2,
            "preview_scale": pytest.approx(0.8),
        }
        assert saved_output_dir.is_dir()

        invalid_scale = client.put(
            "/api/v1/settings",
            json={
                "output_dir": str(saved_output_dir),
                "target_pages": 2,
                "preview_scale": 0.9,
            },
        )
        assert invalid_scale.status_code == 422
        assert invalid_scale.json()["error"]["code"] == "VALIDATION_ERROR"
        invalid_pages = client.put(
            "/api/v1/settings",
            json={
                "output_dir": str(saved_output_dir),
                "target_pages": 4,
                "preview_scale": 0.7,
            },
        )
        assert invalid_pages.status_code == 422
        assert client.get("/api/v1/settings").json() == updated.json()

    restarted_settings = AppSettings.model_validate(
        {
            "generation": {
                "output_dir": str(tmp_path / "different-config-output"),
                "target_pages": 3,
                "enable_pdf": False,
            }
        }
    )
    restarted_store = WorkbenchStore(database_path)
    restarted_workbench = WorkbenchService(
        restarted_store,
        restarted_settings,
        workflows=_fake_workflows(),
    )
    restarted_app = create_app(
        restarted_settings,
        workbench=restarted_workbench,
        store=restarted_store,
    )
    with TestClient(restarted_app, base_url="http://127.0.0.1:8765") as client:
        client.headers.update({"X-Resume-Token": restarted_app.state.api_token})
        restored = client.get("/api/v1/settings")
        assert restored.status_code == 200, restored.text
        assert restored.json() == updated.json()
        assert restarted_settings.generation.output_dir == str(saved_output_dir)
        assert restarted_settings.generation.target_pages == 2


def _wait_for_task(client: TestClient, task_id: str) -> dict[str, Any]:
    last: dict[str, Any] | None = None
    for _ in range(300):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["state"] in TERMINAL_TASK_STATES:
            return last
        time.sleep(0.01)
    raise AssertionError(f"task did not finish: {last}")


def _completed_task(client: TestClient, response) -> dict[str, Any]:
    assert response.status_code == 202, response.text
    submitted = response.json()
    completed = _wait_for_task(client, submitted["task_id"])
    assert completed["state"] == "completed", completed
    assert completed["progress"] == 100
    assert completed["result"] is not None
    return completed


def _find_block(resume: dict[str, Any], block_id: str) -> dict[str, Any]:
    return next(
        block
        for section in resume["sections"]
        for block in section["blocks"]
        if block["id"] == block_id
    )


def _create_material_job_and_confirmed_strategy(
    client: TestClient,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    material_response = client.post(
        "/api/v1/profile/materials",
        json={
            "type": "project",
            "title": "订单系统",
            "content": "参与使用 Python 开发订单接口",
            "technologies": ["Python"],
            "facts": ["参与使用 Python 开发订单接口"],
            "responsibility_level": "participated",
        },
    )
    assert material_response.status_code == 201, material_response.text
    material = material_response.json()

    job_response = client.post(
        "/api/v1/jobs",
        json={
            "company": "示例科技",
            "role": "Python 后端工程师",
            "jd_text": "招聘 Python 后端工程师，负责接口开发。",
        },
    )
    assert job_response.status_code == 201, job_response.text
    job = job_response.json()

    analysis_task = _completed_task(
        client,
        client.post(f"/api/v1/jobs/{job['id']}/analysis"),
    )
    analysis = analysis_task["result"]
    assert analysis["job_id"] == job["id"]
    persisted_analysis = client.get(f"/api/v1/jobs/{job['id']}/analysis")
    assert persisted_analysis.status_code == 200
    assert persisted_analysis.json()["id"] == analysis["id"]

    strategy_task = _completed_task(
        client,
        client.post(f"/api/v1/jobs/{job['id']}/strategy"),
    )
    draft_strategy = strategy_task["result"]
    assert draft_strategy["state"] == "draft"
    confirmed_response = client.post(
        f"/api/v1/strategies/{draft_strategy['id']}/confirm",
        json={"expected_revision": draft_strategy["revision"]},
    )
    assert confirmed_response.status_code == 200, confirmed_response.text
    confirmed = confirmed_response.json()
    assert confirmed["confirmed"] is True
    assert confirmed["revision"] == draft_strategy["revision"] + 1
    return material, job, confirmed


def test_default_profile_and_material_crud_with_revision_conflict(workbench_api) -> None:
    client, store = workbench_api

    first = client.get("/api/v1/profile")
    assert first.status_code == 200
    empty_profile = first.json()
    assert empty_profile["basic_info"] == {}
    assert empty_profile["materials"] == []
    assert empty_profile["revision"] == 1

    second = client.get("/api/v1/profile").json()
    assert second["id"] == empty_profile["id"]

    created_response = client.post(
        "/api/v1/profile/materials",
        json={
            "type": "project",
            "title": "订单系统",
            "content": "参与使用 Python 开发订单接口",
            "technologies": ["Python"],
            "facts": ["参与使用 Python 开发订单接口", "参与编写接口测试"],
            "selected": True,
        },
    )
    assert created_response.status_code == 201, created_response.text
    created = created_response.json()
    assert created["revision"] == 1
    assert created["selected"] is True

    updated_response = client.patch(
        f"/api/v1/profile/materials/{created['id']}",
        json={
            "expected_revision": created["revision"],
            "title": "订单平台",
            "selected": False,
        },
    )
    assert updated_response.status_code == 200, updated_response.text
    updated = updated_response.json()
    assert updated["title"] == "订单平台"
    assert updated["selected"] is False
    assert updated["revision"] == 2
    assert updated["content"] == created["content"]
    assert updated["facts"] == created["facts"]

    stale_write = client.patch(
        f"/api/v1/profile/materials/{created['id']}",
        json={"expected_revision": created["revision"], "title": "过期写入"},
    )
    assert stale_write.status_code == 409
    assert stale_write.json()["error"]["code"] == "REVISION_CONFLICT"

    deleted = client.delete(
        f"/api/v1/profile/materials/{created['id']}",
        params={"expected_revision": updated["revision"]},
    )
    assert deleted.status_code == 204
    assert client.get("/api/v1/profile").json()["materials"] == []
    archived = store.get_material(created["id"])
    assert archived.archived_at is not None
    assert archived.revision == updated["revision"] + 1


def test_full_workbench_api_flow_with_proposal_restore_and_docx_export(workbench_api) -> None:
    client, store = workbench_api
    material, job, confirmed = _create_material_job_and_confirmed_strategy(client)

    resume_task = _completed_task(
        client,
        client.post(
            f"/api/v1/jobs/{job['id']}/resumes",
            json={"strategy_id": confirmed["id"]},
        ),
    )
    generated = resume_task["result"]
    resume_id = generated["id"]
    assert generated["target_company"] == "示例科技"
    assert generated["current_version_id"]
    section = generated["sections"][0]
    block = section["blocks"][0]
    assert block["source_material_ids"] == [material["id"]]

    combined_section_update = client.patch(
        f"/api/v1/resumes/{resume_id}/sections/{section['id']}",
        json={
            "expected_revision": section["revision"],
            "title": "核心项目经历",
            "visible": True,
            "locked": True,
        },
    )
    assert combined_section_update.status_code == 200, combined_section_update.text
    locked_section = combined_section_update.json()
    assert locked_section["title"] == "核心项目经历"
    assert locked_section["locked"] is True
    assert locked_section["revision"] == section["revision"] + 1

    section_locked_rewrite = client.post(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/rewrite",
        json={"mode": "alternative", "base_revision": block["revision"]},
    )
    assert section_locked_rewrite.status_code == 403
    assert section_locked_rewrite.json()["error"]["code"] == "LOCKED_CONTENT"

    stale_section_update = client.patch(
        f"/api/v1/resumes/{resume_id}/sections/{section['id']}",
        json={
            "expected_revision": section["revision"],
            "title": "不应部分写入",
            "locked": False,
        },
    )
    assert stale_section_update.status_code == 409
    still_locked = client.get(f"/api/v1/resumes/{resume_id}").json()["sections"][0]
    assert still_locked["title"] == "核心项目经历"
    assert still_locked["locked"] is True

    unlocked_section_response = client.patch(
        f"/api/v1/resumes/{resume_id}/sections/{section['id']}",
        json={"expected_revision": locked_section["revision"], "locked": False},
    )
    assert unlocked_section_response.status_code == 200, unlocked_section_response.text
    unlocked_section = unlocked_section_response.json()
    assert unlocked_section["locked"] is False

    edited_response = client.patch(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}",
        json={
            "expected_revision": block["revision"],
            "text": "参与使用 Python 维护订单接口",
        },
    )
    assert edited_response.status_code == 200, edited_response.text
    edited = edited_response.json()
    assert edited["revision"] == block["revision"] + 1

    stale_edit = client.patch(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}",
        json={"expected_revision": block["revision"], "text": "不应写入"},
    )
    assert stale_edit.status_code == 409
    assert stale_edit.json()["error"]["code"] == "REVISION_CONFLICT"

    locked_response = client.put(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/lock",
        json={"locked": True, "expected_revision": edited["revision"]},
    )
    assert locked_response.status_code == 200, locked_response.text
    locked = locked_response.json()
    assert locked["locked"] is True

    rejected_edit = client.patch(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}",
        json={"expected_revision": locked["revision"], "text": "锁定后不能修改"},
    )
    assert rejected_edit.status_code == 403
    assert rejected_edit.json()["error"]["code"] == "LOCKED_CONTENT"

    unlocked_response = client.put(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/lock",
        json={"locked": False, "expected_revision": locked["revision"]},
    )
    assert unlocked_response.status_code == 200, unlocked_response.text
    unlocked = unlocked_response.json()

    rewrite_task = _completed_task(
        client,
        client.post(
            f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/rewrite",
            json={"mode": "alternative", "base_revision": unlocked["revision"]},
        ),
    )
    proposal = rewrite_task["result"]
    assert proposal["block_id"] == block["id"]
    assert proposal["proposed_text"] == "参与 Python 订单接口开发"
    assert proposal["base_revision"] == unlocked["revision"]

    after_rewrite = client.get(f"/api/v1/resumes/{resume_id}").json()
    unchanged = _find_block(after_rewrite, block["id"])
    assert unchanged["text"] == edited["text"]
    assert unchanged["revision"] == unlocked["revision"]

    saved_response = client.post(
        f"/api/v1/resumes/{resume_id}/versions",
        json={"name": "人工校订版", "note": "用于恢复验证"},
    )
    assert saved_response.status_code == 201, saved_response.text
    saved_version = saved_response.json()
    assert saved_version["name"] == "人工校订版"
    assert saved_version["note"] == "用于恢复验证"
    assert client.get(f"/api/v1/resumes/{resume_id}").json()["current_version_id"] == saved_version["id"]

    rewriter = client.app.state.workbench.workflows.rewrite
    assert isinstance(rewriter, FakeBlockRewriteWorkflow)
    rewriter.pause = True
    rewriter.started.clear()
    rewriter.release.clear()
    stale_rewrite_response = client.post(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/rewrite",
        json={"mode": "alternative", "base_revision": unchanged["revision"]},
    )
    assert stale_rewrite_response.status_code == 202, stale_rewrite_response.text
    try:
        assert rewriter.started.wait(2), "rewrite workflow did not start"
        lock_during_rewrite = client.patch(
            f"/api/v1/resumes/{resume_id}/sections/{section['id']}",
            json={"expected_revision": unlocked_section["revision"], "locked": True},
        )
        assert lock_during_rewrite.status_code == 200, lock_during_rewrite.text
        section_locked_during_rewrite = lock_during_rewrite.json()
    finally:
        rewriter.release.set()
    stale_rewrite = _wait_for_task(client, stale_rewrite_response.json()["task_id"])
    assert stale_rewrite["state"] == "failed"
    assert stale_rewrite["error"]["code"] == "AI_RESULT_STALE"

    unlock_after_rewrite = client.patch(
        f"/api/v1/resumes/{resume_id}/sections/{section['id']}",
        json={
            "expected_revision": section_locked_during_rewrite["revision"],
            "locked": False,
        },
    )
    assert unlock_after_rewrite.status_code == 200, unlock_after_rewrite.text
    temporary_response = client.patch(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}",
        json={"expected_revision": unchanged["revision"], "text": "临时待撤销内容"},
    )
    assert temporary_response.status_code == 200, temporary_response.text
    temporary = temporary_response.json()
    assert temporary["text"] == "临时待撤销内容"
    lock_before_restore = client.put(
        f"/api/v1/resumes/{resume_id}/blocks/{block['id']}/lock",
        json={"locked": True, "expected_revision": temporary["revision"]},
    )
    assert lock_before_restore.status_code == 200, lock_before_restore.text
    assert lock_before_restore.json()["locked"] is True
    dirty_resume = client.get(f"/api/v1/resumes/{resume_id}").json()
    assert dirty_resume["current_version_id"] is None

    restored_response = client.post(f"/api/v1/versions/{saved_version['id']}/restore")
    assert restored_response.status_code == 200, restored_response.text
    restored = restored_response.json()
    restored_block = restored["sections"][0]["blocks"][0]
    assert restored_block["text"] == edited["text"]
    assert restored_block["locked"] is False
    assert restored_block["id"] != block["id"]
    assert restored["current_version_id"] == saved_version["id"]
    versions = client.get(f"/api/v1/resumes/{resume_id}/versions").json()
    assert len(versions) >= 3
    saved_from_list = next(item for item in versions if item["id"] == saved_version["id"])
    assert saved_from_list["name"] == "人工校订版"
    assert saved_from_list["note"] == "用于恢复验证"

    tasks_before_invalid_requests = len(store.list_ai_tasks())
    invalid_export = client.post(
        f"/api/v1/resumes/{resume_id}/exports",
        json={"formats": ["exe"]},
    )
    assert invalid_export.status_code == 422
    assert invalid_export.json()["error"]["code"] == "VALIDATION_ERROR"
    missing_revision = client.post(
        f"/api/v1/strategies/{confirmed['id']}/confirm",
        json={},
    )
    assert missing_revision.status_code == 422
    assert missing_revision.json()["error"]["code"] == "VALIDATION_ERROR"
    null_revision = client.post(
        f"/api/v1/strategies/{confirmed['id']}/confirm",
        json={"expected_revision": None},
    )
    assert null_revision.status_code == 422
    assert null_revision.json()["error"]["code"] == "VALIDATION_ERROR"
    invalid_query = client.delete(
        f"/api/v1/profile/materials/{material['id']}",
        params={"expected_revision": "not-an-integer"},
    )
    assert invalid_query.status_code == 422
    assert invalid_query.json()["error"]["code"] == "VALIDATION_ERROR"
    missing_task = client.get("/api/v1/tasks/not-a-task")
    assert missing_task.status_code == 404
    assert missing_task.json()["error"]["code"] == "TASK_NOT_FOUND"
    assert len(store.list_ai_tasks()) == tasks_before_invalid_requests

    export_task = _completed_task(
        client,
        client.post(
            f"/api/v1/resumes/{resume_id}/exports",
            json={"formats": ["docx"]},
        ),
    )
    artifacts = export_task["result"]["artifacts"]
    assert [item["kind"] for item in artifacts] == ["docx"]
    exported_path = Path(artifacts[0]["path"])
    assert exported_path.is_file()
    assert exported_path.suffix.casefold() == ".docx"
    assert store.list_ai_artifacts(resume_id)[0].path == str(exported_path)

    archived_response = client.delete(
        f"/api/v1/profile/materials/{material['id']}",
        params={"expected_revision": material["revision"]},
    )
    assert archived_response.status_code == 204
    assert client.get("/api/v1/profile").json()["materials"] == []
    archived_material = store.get_material(material["id"])
    assert archived_material.archived_at is not None
    assert store.get_resume_block(restored_block["id"]).source_material_ids == [material["id"]]

    current_job = next(item for item in client.get("/api/v1/jobs").json() if item["id"] == job["id"])
    assert current_job["analysis_id"] is None
    assert current_job["strategy_id"] is None
    assert current_job["resume_id"] == resume_id
    missing_current_analysis = client.get(f"/api/v1/jobs/{job['id']}/analysis")
    assert missing_current_analysis.status_code == 404
    assert missing_current_analysis.json()["error"]["code"] == "RESOURCE_NOT_FOUND"
    no_stale_strategy_task = client.post(f"/api/v1/jobs/{job['id']}/strategy")
    assert no_stale_strategy_task.status_code == 400
    assert no_stale_strategy_task.json()["error"]["code"] == "ANALYSIS_REQUIRED"


def test_profile_import_batch_is_atomic_when_a_material_conflicts(workbench_api) -> None:
    client, store = workbench_api
    profile = client.get("/api/v1/profile").json()
    existing_response = client.post(
        "/api/v1/profile/materials",
        json={
            "type": "project",
            "title": "既有素材",
            "content": "参与使用 Python 开发接口",
            "facts": ["参与使用 Python 开发接口"],
        },
    )
    assert existing_response.status_code == 201
    existing = existing_response.json()
    before = client.get("/api/v1/profile").json()

    unique_material_id = str(uuid.uuid4())
    importer = client.app.state.workbench.workflows.profile_import
    assert isinstance(importer, FakeProfileImportWorkflow)
    importer.payload = {
        "basic_info": {"name": {"value": "不应部分写入"}},
        "materials": [
            {
                "material_id": unique_material_id,
                "material_type": "project",
                "title": "本应回滚的素材",
                "source_excerpt": "参与使用 Python 开发接口",
                "facts": [
                    {
                        "fact_id": str(uuid.uuid4()),
                        "evidence_id": str(uuid.uuid4()),
                        "text": "参与使用 Python 开发接口",
                        "quantitative_values": [],
                    }
                ],
            },
            {
                # The second insert conflicts after the first one has executed.
                # The aggregate transaction must roll both profile and material
                # changes back.
                "material_id": existing["id"],
                "material_type": "project",
                "title": "冲突素材",
                "source_excerpt": "重复主键",
                "facts": [],
            },
        ],
        "warnings": [],
    }
    submitted = client.post(
        "/api/v1/profile/import",
        json={"text": "新的待导入简历原文"},
    )
    assert submitted.status_code == 202, submitted.text
    failed = _wait_for_task(client, submitted.json()["task_id"])
    assert failed["state"] == "failed"
    assert failed["error"]["code"] == "INTERNAL_ERROR"

    after = client.get("/api/v1/profile").json()
    assert after["id"] == profile["id"]
    assert after["revision"] == before["revision"]
    assert after["basic_info"] == before["basic_info"]
    assert after["raw_text"] == before["raw_text"]
    assert [item["id"] for item in after["materials"]] == [existing["id"]]
    all_material_ids = {
        item.material_id
        for item in store.list_materials(profile["id"], include_archived=True)
    }
    assert all_material_ids == {existing["id"]}
    assert unique_material_id not in all_material_ids


def test_generated_resume_aggregate_rolls_back_on_invalid_block_graph(workbench_api) -> None:
    client, store = workbench_api
    _material, job, confirmed = _create_material_job_and_confirmed_strategy(client)
    generator = client.app.state.workbench.workflows.generation
    assert isinstance(generator, FakeResumeGenerationWorkflow)
    generator.duplicate_block_id = True

    submitted = client.post(
        f"/api/v1/jobs/{job['id']}/resumes",
        json={"strategy_id": confirmed["id"]},
    )
    assert submitted.status_code == 202, submitted.text
    failed = _wait_for_task(client, submitted.json()["task_id"])
    assert failed["state"] == "failed"
    assert failed["error"]["code"] == "INTERNAL_ERROR"
    assert store.list_resumes(target_job_id=job["id"]) == []
    with store.database.connection() as connection:
        assert connection.execute("SELECT COUNT(*) FROM resumes").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM resume_sections").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM resume_blocks").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM resume_versions").fetchone()[0] == 0


def test_section_fields_lock_and_block_order_are_one_atomic_write(workbench_api) -> None:
    client, store = workbench_api
    material, job, confirmed = _create_material_job_and_confirmed_strategy(client)
    generated_task = _completed_task(
        client,
        client.post(
            f"/api/v1/jobs/{job['id']}/resumes",
            json={"strategy_id": confirmed["id"]},
        ),
    )
    resume = generated_task["result"]
    section = resume["sections"][0]
    first = section["blocks"][0]
    second_record = store.create_resume_block(
        resume["id"],
        section["id"],
        "bullet",
        {"text": "第二条内容", "visible": True},
        order_index=1,
        source_material_ids=[material["id"]],
    )
    locked_second = store.set_resume_block_lock(
        second_record.block_id,
        True,
        expected_revision=second_record.revision,
    )

    rejected = client.patch(
        f"/api/v1/resumes/{resume['id']}/sections/{section['id']}",
        json={
            "expected_revision": section["revision"],
            "title": "不应部分写入",
            "locked": True,
            "block_ids": [locked_second.block_id, first["id"]],
        },
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "LOCKED_CONTENT"
    unchanged_section = store.get_resume_section(section["id"])
    unchanged_blocks = store.list_resume_blocks(resume["id"], section_id=section["id"])
    assert unchanged_section.title == section["title"]
    assert unchanged_section.locked is False
    assert unchanged_section.revision == section["revision"]
    assert [(item.block_id, item.order_index) for item in unchanged_blocks] == [
        (first["id"], 0),
        (locked_second.block_id, 1),
    ]

    unlocked_second = store.set_resume_block_lock(
        locked_second.block_id,
        False,
        expected_revision=locked_second.revision,
    )
    committed = client.patch(
        f"/api/v1/resumes/{resume['id']}/sections/{section['id']}",
        json={
            "expected_revision": section["revision"],
            "title": "原子重排后的标题",
            "locked": True,
            "block_ids": [unlocked_second.block_id, first["id"]],
        },
    )
    assert committed.status_code == 200, committed.text
    committed_section = committed.json()
    assert committed_section["title"] == "原子重排后的标题"
    assert committed_section["locked"] is True
    assert [item["id"] for item in committed_section["blocks"]] == [
        unlocked_second.block_id,
        first["id"],
    ]


def test_locked_blocks_are_never_reused_across_target_jobs(workbench_api) -> None:
    client, _store = workbench_api
    _material_one, first_job, first_strategy = _create_material_job_and_confirmed_strategy(client)
    first_resume = _completed_task(
        client,
        client.post(
            f"/api/v1/jobs/{first_job['id']}/resumes",
            json={"strategy_id": first_strategy["id"]},
        ),
    )["result"]
    first_block = first_resume["sections"][0]["blocks"][0]
    locked = client.put(
        f"/api/v1/resumes/{first_resume['id']}/blocks/{first_block['id']}/lock",
        json={"locked": True, "expected_revision": first_block["revision"]},
    )
    assert locked.status_code == 200, locked.text

    _material_two, second_job, second_strategy = _create_material_job_and_confirmed_strategy(client)
    second_resume = _completed_task(
        client,
        client.post(
            f"/api/v1/jobs/{second_job['id']}/resumes",
            json={"strategy_id": second_strategy["id"]},
        ),
    )["result"]
    assert second_resume["job_id"] == second_job["id"]
    generator = client.app.state.workbench.workflows.generation
    assert isinstance(generator, FakeResumeGenerationWorkflow)
    assert generator.last_locked_blocks == []
