from __future__ import annotations

from pathlib import Path

from docx import Document

from app.render.workbench_renderer import WorkbenchDocxRenderer


ROOT = Path(__file__).resolve().parents[1]


def test_workbench_renderer_honors_dynamic_order_and_visibility(tmp_path: Path) -> None:
    output = tmp_path / "workbench.docx"
    snapshot = {
        "profile": {
            "basic_info": {
                "name": "测试用户",
                "phone": "13800000000",
                "email": "user@example.com",
                "location": "杭州",
            }
        },
        "resume": {"target_role": "Python 后端工程师"},
        "sections": [
            {
                "id": "skills",
                "kind": "skills",
                "position": 2,
                "blocks": [
                    {"id": "hidden", "content": "不应出现", "visible": False},
                    {"id": "skill", "content": "Python、FastAPI、SQLite", "position": 1},
                ],
            },
            {
                "id": "summary",
                "kind": "summary",
                "position": 1,
                "blocks": [{"id": "intro", "content": "专注本地工具开发。"}],
            },
        ],
    }

    WorkbenchDocxRenderer(ROOT / "templates" / "base_resume.docx").render(snapshot, output)

    document = Document(output)
    text = "\n".join(
        [paragraph.text for paragraph in document.paragraphs]
        + [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    )
    assert output.is_file()
    assert "测试用户" in text
    assert "Python 后端工程师" in text
    assert "专注本地工具开发。" in text
    assert "Python、FastAPI、SQLite" in text
    assert "不应出现" not in text
    assert text.index("个人简介") < text.index("专业技能")
