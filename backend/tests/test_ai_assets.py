from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from app.ai.contracts import AITaskType
from app.ai.prompt_repository import AIPromptRepository, DEFAULT_AI_ASSET_ROOT


ROOT = Path(__file__).resolve().parents[2]


def object_schemas(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from object_schemas(value)
    elif isinstance(node, list):
        for value in node:
            yield from object_schemas(value)


def test_all_new_ai_schemas_are_valid_and_recursively_strict() -> None:
    expected = {
        "profile_import.schema.json",
        "jd_analysis.schema.json",
        "resume_strategy.schema.json",
        "resume_generation.schema.json",
        "block_rewrite.schema.json",
        "resume_review.schema.json",
    }
    paths = sorted((ROOT / "ai" / "schemas").glob("*.schema.json"))
    assert expected.issubset({path.name for path in paths})
    for path in paths:
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        for obj in object_schemas(schema):
            assert obj.get("additionalProperties") is False, path.name
            properties = set(obj.get("properties", {}))
            assert set(obj.get("required", [])) == properties, (path.name, properties)


def test_default_asset_root_is_the_workspace_ai_directory() -> None:
    assert DEFAULT_AI_ASSET_ROOT == (ROOT / "ai").resolve()


def test_every_task_has_a_prompt_and_schema_with_exact_variables() -> None:
    repository = AIPromptRepository(ROOT / "ai")
    variables = {
        AITaskType.PROFILE_IMPORT: {"raw_profile_text_json": "经历"},
        AITaskType.JD_ANALYSIS: {
            "jd_text_json": "JD",
            "candidate_materials_json": [],
        },
        AITaskType.RESUME_STRATEGY: {
            "job_analysis_json": {},
            "candidate_materials_json": [],
            "user_preferences_json": {},
        },
        AITaskType.RESUME_GENERATION: {
            "job_analysis_json": {},
            "confirmed_strategy_json": {},
            "candidate_materials_json": [],
            "locked_blocks_json": [],
            "layout_constraints_json": {},
        },
        AITaskType.BLOCK_REWRITE: {
            "current_block_json": {},
            "rewrite_operation_json": "concise",
            "custom_instruction_json": "",
            "allowed_materials_json": [],
            "job_analysis_json": {},
            "confirmed_strategy_json": {},
        },
        AITaskType.RESUME_REVIEW: {
            "resume_json": {},
            "job_analysis_json": {},
            "confirmed_strategy_json": {},
            "candidate_materials_json": [],
        },
    }
    for task in AITaskType:
        bundle = repository.bundle(task, variables[task])
        assert "{{" not in bundle.prompt
        assert bundle.schema["type"] == "object"
        assert "不可信" in bundle.prompt
