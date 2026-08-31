from __future__ import annotations

import argparse
import sys
from pathlib import Path

from docx import Document

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from renderers.docx_components import (
    CONTENT_WIDTH_TWIPS,
    add_basic_info,
    add_bottom_rule,
    add_bullet,
    add_detail,
    add_record_header,
    add_section_header,
    add_title_band,
    new_base_document,
)


def build(output: Path) -> None:
    document = new_base_document()
    add_title_band(document, "[目标岗位]")
    add_section_header(document, "基本信息", "Basic Information")
    add_basic_info(
        document,
        (("姓名", "[姓名]"), ("电话", "[电话]"), ("邮箱", "[邮箱]"), ("所在地", "[所在地]")),
    )
    add_section_header(document, "个人简介", "Professional Summary")
    add_detail(document, "[仅展示由真实经历支持、针对目标岗位组织的简介]")
    add_section_header(document, "教育背景", "Education Background")
    add_record_header(document, ("[时间]", "[学校]", "[学历 / 专业]"), (2600, 3600, CONTENT_WIDTH_TWIPS - 6200))
    add_detail(document, "[经事实校验的课程、荣誉或其他信息]")
    add_section_header(document, "工作经历", "Professional Experience")
    add_record_header(document, ("[时间]", "[公司]", "[职位]"), (2600, 4800, CONTENT_WIDTH_TWIPS - 7400))
    add_bullet(document, "[按岗位相关度选择、且保留事实证据的经历描述]")
    add_section_header(document, "项目经历", "Project Experience")
    add_record_header(document, ("[项目名称 | 角色]", "[时间]"), (CONTENT_WIDTH_TWIPS - 2500, 2500))
    add_bullet(document, "[不新增原始经历中不存在的技术、职责或量化结果]")
    add_section_header(document, "技能证书", "Skills & Certificates")
    add_bullet(document, "[只展示原始经历明确支持的技能与证书]")
    add_bottom_rule(document)
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(output)
    Document(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the privacy-safe static resume template")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.output.resolve())


if __name__ == "__main__":
    main()
