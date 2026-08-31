from __future__ import annotations

import json
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.ai.executor import StructuredAIExecutor  # noqa: E402
from app.ai.providers.codex_cli import CodexCLIProvider  # noqa: E402
from app.ai.workflows import (  # noqa: E402
    BlockRewriteWorkflow,
    JDAnalysisWorkflow,
    ProfileImportWorkflow,
    ResumeGenerationWorkflow,
    ResumeReviewWorkflow,
    ResumeStrategyWorkflow,
)
from app.resume.fact_validator import validate_ai_block_content  # noqa: E402


PROFILE_TEXT = """测试候选人（所有信息均为虚构），电话 13800000000，邮箱 candidate@example.com，所在地杭州。
2021.09-2025.06 就读于示例大学，计算机科学与技术专业，本科。
2024.07-2024.10 在示例科技有限公司担任 Python 后端开发实习生，参与订单接口开发，使用 Python、FastAPI 和 PostgreSQL，将平均响应时间从 260ms 优化到 180ms。
2024.03-2024.06 参与校园活动管理系统项目，使用 Python 和 PostgreSQL，完成活动发布与报名功能。
技能：Python、FastAPI、PostgreSQL、Pytest、Git。
"""

JD_TEXT = """示例公司招聘 Python 后端工程师。
核心职责：开发和维护后端 API，参与接口性能优化，编写自动化测试。
要求：熟悉 Python、FastAPI、PostgreSQL，具备接口开发经验；了解 Pytest 和 Git 优先。
"""


def guard_material(material: dict) -> dict:
    return {
        **material,
        "id": material["material_id"],
        "content": material.get("source_excerpt", ""),
        "source_text": material.get("source_excerpt", ""),
        "metrics": [
            value
            for fact in material.get("facts", [])
            for value in fact.get("quantitative_values", [])
        ],
    }


def main() -> None:
    provider = CodexCLIProvider(timeout_seconds=300)
    executor = StructuredAIExecutor(
        provider,
        timeout_seconds=300,
        max_attempts=2,
        retry_delay_seconds=0.1,
    )
    try:
        profile = ProfileImportWorkflow(executor).run(PROFILE_TEXT)
        materials = profile.payload["materials"]
        analysis = JDAnalysisWorkflow(executor).run(JD_TEXT, materials)
        strategy = ResumeStrategyWorkflow(executor).run(analysis.payload, materials)
        confirmed_strategy = {**strategy.payload, "status": "confirmed"}
        resume = ResumeGenerationWorkflow(executor).run(
            analysis.payload,
            confirmed_strategy,
            materials,
            layout_constraints={"target_pages": 1, "preserve_locked": True},
        )
        generated_blocks = [
            block
            for section in resume.payload["sections"]
            for block in section["blocks"]
        ]
        if not generated_blocks:
            raise RuntimeError("real generation returned no blocks")
        for block in generated_blocks:
            validate_ai_block_content(
                block["text"],
                block["source_material_ids"],
                [guard_material(item) for item in materials],
            )
        source_block = generated_blocks[0]
        rewrite = BlockRewriteWorkflow(executor).run(
            source_block,
            "concise",
            materials,
            analysis=analysis.payload,
            confirmed_strategy=confirmed_strategy,
        )
        validate_ai_block_content(
            rewrite.payload["text"],
            rewrite.payload["source_material_ids"],
            [guard_material(item) for item in materials],
        )
        review = ResumeReviewWorkflow(executor).run(
            resume.payload,
            analysis.payload,
            confirmed_strategy,
            materials,
        )
        print(
            json.dumps(
                {
                    "provider": provider.name,
                    "profile_material_count": len(materials),
                    "analysis_core_count": len(analysis.payload["core_requirements"]),
                    "strategy_section_order": strategy.payload["section_order"],
                    "resume_section_count": len(resume.payload["sections"]),
                    "resume_block_count": len(generated_blocks),
                    "rewrite_changed": rewrite.payload["text"] != source_block["text"],
                    "review_finding_count": len(review.payload["findings"]),
                    "attempt_counts": {
                        "profile": profile.attempt_count,
                        "analysis": analysis.attempt_count,
                        "strategy": strategy.attempt_count,
                        "resume": resume.attempt_count,
                        "rewrite": rewrite.attempt_count,
                        "review": review.attempt_count,
                    },
                },
                ensure_ascii=False,
            )
        )
    finally:
        executor.close()


if __name__ == "__main__":
    main()
