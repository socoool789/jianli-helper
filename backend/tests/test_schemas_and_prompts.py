from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
AI_ROOT = ROOT.parent / "ai"


def _objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from _objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _objects(value)


def test_all_ai_schemas_are_valid_and_strict() -> None:
    paths = sorted((AI_ROOT / "schemas").glob("*.schema.json"))
    assert {
        "candidate_profile.schema.json",
        "compressed_resume.schema.json",
        "fact_guard.schema.json",
        "resume.schema.json",
        "profile_import.schema.json",
        "jd_analysis.schema.json",
        "resume_strategy.schema.json",
        "resume_generation.schema.json",
        "block_rewrite.schema.json",
        "resume_review.schema.json",
    }.issubset({path.name for path in paths})
    for path in paths:
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        objects = list(_objects(schema))
        assert objects
        for node in objects:
            assert node.get("additionalProperties") is False, path.name
            assert set(node.get("required", [])) == set(node.get("properties", {})), path.name


def test_prompts_are_external_stateless_and_treat_inputs_as_untrusted() -> None:
    legacy_names = {
        "fact_guard.md",
        "input_normalizer.md",
        "resume_compressor.md",
        "resume_generator.md",
    }
    paths = sorted(path for path in (AI_ROOT / "prompts").glob("*.md") if path.name in legacy_names)
    assert {path.name for path in paths} == legacy_names
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "无状态" in text
        assert "不可信" in text
        assert "不使用任何工具" in text
        assert "Schema" in text
        assert "{{" in text and "}}" in text


def test_project_has_no_openai_sdk_or_api_key_dependency() -> None:
    dependency_text = (ROOT / "requirements.txt").read_text(encoding="utf-8").casefold()
    assert "openai" not in dependency_text
    source_text = "\n".join(
        path.read_text(encoding="utf-8")
        for folder in (ROOT / "app", ROOT / "services", ROOT / "renderers")
        for path in folder.rglob("*.py")
    )
    assert "OPENAI_API_KEY" not in source_text
    assert "import openai" not in source_text
    assert "from openai" not in source_text


def test_generator_requires_neutral_responsibility_wording_in_summary() -> None:
    prompt = (AI_ROOT / "prompts" / "resume_generator.md").read_text(encoding="utf-8")
    assert "简介必须使用中性的经验描述" in prompt
    assert "责任等级只在引用单一、同等级事实的 bullet 中原样表达" in prompt
