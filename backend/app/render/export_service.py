from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path
from typing import Any

from app.api.presenters import block_view
from app.config import TEMPLATE_ROOT, AppSettings
from app.db.store import WorkbenchStore
from app.domain.models import ArtifactKind
from app.render.workbench_renderer import WorkbenchDocxRenderer
from renderers.pdf_renderer import PdfRenderer
from services.file_service import reserve_output_pair


def _checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ResumeExportService:
    def __init__(
        self,
        store: WorkbenchStore,
        settings: AppSettings,
        *,
        docx_renderer: WorkbenchDocxRenderer | None = None,
        pdf_renderer: PdfRenderer | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.docx_renderer = docx_renderer or WorkbenchDocxRenderer(
            TEMPLATE_ROOT / "base_resume.docx"
        )
        self.pdf_renderer = pdf_renderer or PdfRenderer()

    def snapshot(self, resume_id: str) -> dict[str, Any]:
        resume = self.store.get_resume(resume_id)
        profile = self.store.get_profile(resume.profile_id)
        job = self.store.get_target_job(resume.target_job_id)
        sections = self.store.list_resume_sections(resume_id)
        blocks = self.store.list_resume_blocks(resume_id)
        return {
            "profile": {"basic_info": profile.basic_info},
            "resume": {
                "id": resume.resume_id,
                "title": resume.title,
                "target_role": job.role or resume.title,
                "target_company": job.company or "",
                "target_pages": resume.target_pages,
            },
            "sections": [
                {
                    "id": section.section_id,
                    "kind": section.section_type,
                    "title": section.title,
                    "position": section.order_index,
                    "visible": section.visible,
                    "locked": section.locked,
                    "blocks": [
                        {
                            **block_view(block),
                            "kind": block.block_type,
                            "position": block.order_index,
                        }
                        for block in blocks
                        if block.section_id == section.section_id
                    ],
                }
                for section in sections
            ],
        }

    def export(self, resume_id: str, formats: set[str]) -> dict[str, Any]:
        if not formats or not formats.issubset({"docx", "pdf"}):
            raise ValueError("formats must contain docx and/or pdf")
        resume = self.store.get_resume(resume_id)
        job = self.store.get_target_job(resume.target_job_id)
        snapshot = self.snapshot(resume_id)
        output_dir = self.settings.output_dir
        artifacts: list[dict[str, Any]] = []
        warnings: list[str] = []

        with reserve_output_pair(
            output_dir,
            company=job.company or "",
            role=job.role or resume.title or "定制简历",
        ) as reservation:
            with tempfile.NamedTemporaryFile(
                prefix=".workbench-render-",
                suffix=".docx",
                dir=output_dir,
                delete=False,
            ) as handle:
                temporary_docx = Path(handle.name)
            try:
                self.docx_renderer.render(snapshot, temporary_docx)
                reservation.commit_docx(temporary_docx)
                # Page estimation belongs to the live HTML preview.  Avoid
                # launching Word merely for a DOCX-only export; PDF conversion
                # reports an authoritative page count when its converter can.
                docx_pages: int | None = None
                if "docx" in formats:
                    record = self.store.create_ai_artifact(
                        resume_id,
                        ArtifactKind.DOCX,
                        reservation.docx_path,
                        page_count=docx_pages,
                        checksum_sha256=_checksum(reservation.docx_path),
                    )
                    artifacts.append(
                        {
                            "id": record.artifact_id,
                            "kind": "docx",
                            "path": record.path,
                            "filename": Path(record.path).name,
                            "page_count": record.page_count,
                        }
                    )
                if "pdf" in formats:
                    result = self.pdf_renderer.convert(reservation.docx_path, reservation.pdf_path)
                    docx_pages = result.page_count
                    record = self.store.create_ai_artifact(
                        resume_id,
                        ArtifactKind.PDF,
                        result.path,
                        page_count=result.page_count or docx_pages,
                        checksum_sha256=_checksum(result.path),
                    )
                    artifacts.append(
                        {
                            "id": record.artifact_id,
                            "kind": "pdf",
                            "path": record.path,
                            "filename": Path(record.path).name,
                            "page_count": record.page_count,
                        }
                    )
                    if "docx" not in formats:
                        reservation.docx_path.unlink(missing_ok=True)
                else:
                    reservation.release_pdf_placeholder()
                if docx_pages is not None and docx_pages > resume.target_pages:
                    warnings.append(
                        f"当前文档为 {docx_pages} 页，超过目标 {resume.target_pages} 页；锁定内容未被删减。"
                    )
            finally:
                temporary_docx.unlink(missing_ok=True)

        return {"artifacts": artifacts, "warnings": warnings}


__all__ = ["ResumeExportService"]
