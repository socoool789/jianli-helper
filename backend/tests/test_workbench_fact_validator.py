from __future__ import annotations

import pytest

from app.errors import AppError
from app.resume.fact_validator import validate_ai_block_content


MATERIALS = [
    {
        "id": "mat-1",
        "content": "参与订单接口开发，使用 Python、FastAPI，将平均响应时间从 260ms 优化到 180ms。",
        "technologies": ["Python", "FastAPI"],
        "metrics": ["260ms", "180ms"],
        "responsibility_level": "participated",
    }
]


def test_accepts_grounded_rewrite() -> None:
    validate_ai_block_content(
        "参与 Python、FastAPI 订单接口开发，将平均响应时间从 260ms 优化到 180ms。",
        ["mat-1"],
        MATERIALS,
    )


@pytest.mark.parametrize(
    "content, technical",
    [
        ("使用 Kubernetes 部署订单服务。", "unsupported-technology"),
        ("将接口响应时间优化到 80ms。", "unsupported-numbers"),
        ("主导订单接口开发。", "responsibility-inflation"),
    ],
)
def test_rejects_unsupported_ai_claims(content: str, technical: str) -> None:
    with pytest.raises(AppError) as captured:
        validate_ai_block_content(content, ["mat-1"], MATERIALS)
    assert captured.value.code == "FACT_VALIDATION_FAILED"
    assert technical in (captured.value.technical or "")


def test_rejects_unknown_source_id() -> None:
    with pytest.raises(AppError) as captured:
        validate_ai_block_content("参与订单接口开发。", ["missing"], MATERIALS)
    assert captured.value.code == "MATERIAL_REFERENCE_INVALID"
