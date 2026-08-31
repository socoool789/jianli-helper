from __future__ import annotations

from pathlib import Path

from docx import Document

from app.config import AppSettings
from app.db.store import WorkbenchStore
from app.render.export_service import ResumeExportService


def test_docx_export_uses_persisted_dynamic_resume(tmp_path: Path) -> None:
    store = WorkbenchStore(tmp_path / "workbench.db")
    profile = store.create_profile(
        {"name": "测试用户", "email": "user@example.com", "location": "杭州"}
    )
    material = store.create_material(
        profile.profile_id,
        "project",
        "订单系统",
        {"content": "使用 FastAPI 开发订单接口", "technologies": ["FastAPI"]},
    )
    job = store.create_target_job(
        profile.profile_id,
        "招聘 Python 后端工程师，熟悉 FastAPI。",
        company="示例公司",
        role="Python 后端工程师",
    )
    resume = store.create_resume(
        profile.profile_id,
        job.target_job_id,
        "Python 后端简历",
        section_order=["project"],
    )
    section = store.create_resume_section(resume.resume_id, "project", "项目经历")
    store.create_resume_block(
        resume.resume_id,
        section.section_id,
        "project",
        {"title": "订单系统", "meta": "2025.01 - 2025.06", "text": "使用 FastAPI 开发订单接口"},
        source_material_ids=[material.material_id],
    )
    settings = AppSettings.model_validate(
        {"generation": {"output_dir": str(tmp_path / "outputs"), "enable_pdf": False}}
    )

    result = ResumeExportService(store, settings).export(resume.resume_id, {"docx"})

    assert [item["kind"] for item in result["artifacts"]] == ["docx"]
    path = Path(result["artifacts"][0]["path"])
    assert path.is_file()
    document = Document(path)
    text = "\n".join(
        [paragraph.text for paragraph in document.paragraphs]
        + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    )
    assert "测试用户" in text
    assert "订单系统" in text
    assert "使用 FastAPI 开发订单接口" in text
    assert not path.with_suffix(".pdf").exists()
