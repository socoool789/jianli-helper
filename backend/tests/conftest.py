from __future__ import annotations

import copy

import pytest

from app.models import CandidateProfile, ResumeDocument


RAW_EXPERIENCE = """李明，电话 13800000001，邮箱 liming@example.com，所在地杭州。
2021.09-2025.06 就读于示例大学，计算机科学与技术，本科；学习数据结构与数据库。
2024.07-2024.10 在示例科技有限公司担任 Python 开发实习生，参与订单接口开发，使用 Python、FastAPI 和 PostgreSQL，将接口平均响应时间优化到 120ms。
2024.03-2024.06 独立实现校园活动管理系统，使用 Python 和 PostgreSQL，完成活动发布与报名功能。
技能：Python、FastAPI、PostgreSQL、Git。
"""


def candidate_payload() -> dict:
    evidence = [
        ("ev_name", "李明", "basic_info", "identity"),
        ("ev_phone", "电话 13800000001", "basic_info", "contact"),
        ("ev_email", "邮箱 liming@example.com", "basic_info", "contact"),
        ("ev_location", "所在地杭州", "basic_info", "other"),
        ("ev_school", "2021.09-2025.06 就读于示例大学，计算机科学与技术，本科", "education", "education"),
        ("ev_course", "学习数据结构与数据库", "education", "education"),
        ("ev_exp", "2024.07-2024.10 在示例科技有限公司担任 Python 开发实习生", "internship", "organization"),
        ("ev_exp_fact", "参与订单接口开发，使用 Python、FastAPI 和 PostgreSQL，将接口平均响应时间优化到 120ms", "internship", "result"),
        ("ev_project", "2024.03-2024.06 独立实现校园活动管理系统", "project", "project"),
        ("ev_project_fact", "使用 Python 和 PostgreSQL，完成活动发布与报名功能", "project", "result"),
        ("ev_skills", "技能：Python、FastAPI、PostgreSQL、Git", "skill", "technology"),
    ]
    return {
        "schema_version": "1.0",
        "basic_info": {
            "name": {"value": "李明", "evidence_ids": ["ev_name"]},
            "phone": {"value": "13800000001", "evidence_ids": ["ev_phone"]},
            "email": {"value": "liming@example.com", "evidence_ids": ["ev_email"]},
            "location": {"value": "杭州", "evidence_ids": ["ev_location"]},
            "links": [],
        },
        "education": [
            {
                "education_id": "edu_1",
                "school": {"value": "示例大学", "evidence_ids": ["ev_school"]},
                "degree": {"value": "本科", "evidence_ids": ["ev_school"]},
                "major": {"value": "计算机科学与技术", "evidence_ids": ["ev_school"]},
                "start_date": {"value": "2021.09", "evidence_ids": ["ev_school"]},
                "end_date": {"value": "2025.06", "evidence_ids": ["ev_school"]},
                "location": {"value": None, "evidence_ids": []},
                "details": [
                    {
                        "fact_id": "fact_course",
                        "text": "学习数据结构与数据库",
                        "responsibility_level": "unspecified",
                        "technology_skill_ids": ["skill_pg"],
                        "quantitative_values": [],
                        "evidence_ids": ["ev_course"],
                    }
                ],
            }
        ],
        "experiences": [
            {
                "experience_id": "exp_1",
                "employment_type": "internship",
                "company": {"value": "示例科技有限公司", "evidence_ids": ["ev_exp"]},
                "role": {"value": "Python 开发实习生", "evidence_ids": ["ev_exp"]},
                "start_date": {"value": "2024.07", "evidence_ids": ["ev_exp"]},
                "end_date": {"value": "2024.10", "evidence_ids": ["ev_exp"]},
                "location": {"value": None, "evidence_ids": []},
                "responsibility_level": "participated",
                "responsibility_evidence_ids": ["ev_exp_fact"],
                "facts": [
                    {
                        "fact_id": "fact_exp",
                        "text": "参与订单接口开发并优化响应时间",
                        "responsibility_level": "participated",
                        "technology_skill_ids": ["skill_python", "skill_fastapi", "skill_pg"],
                        "quantitative_values": ["120ms"],
                        "evidence_ids": ["ev_exp_fact"],
                    }
                ],
            }
        ],
        "projects": [
            {
                "project_id": "project_1",
                "name": {"value": "校园活动管理系统", "evidence_ids": ["ev_project"]},
                "role": {"value": None, "evidence_ids": []},
                "start_date": {"value": "2024.03", "evidence_ids": ["ev_project"]},
                "end_date": {"value": "2024.06", "evidence_ids": ["ev_project"]},
                "context": {"value": None, "evidence_ids": []},
                "technology_skill_ids": ["skill_python", "skill_pg"],
                "facts": [
                    {
                        "fact_id": "fact_project",
                        "text": "独立实现活动发布与报名功能",
                        "responsibility_level": "owned",
                        "technology_skill_ids": ["skill_python", "skill_pg"],
                        "quantitative_values": [],
                        "evidence_ids": ["ev_project", "ev_project_fact"],
                    }
                ],
            }
        ],
        "skills": [
            {"skill_id": "skill_python", "name": "Python", "category": "language", "usage_level": "used_in_project", "evidence_ids": ["ev_exp_fact", "ev_skills"]},
            {"skill_id": "skill_fastapi", "name": "FastAPI", "category": "framework", "usage_level": "used_in_work", "evidence_ids": ["ev_exp_fact", "ev_skills"]},
            {"skill_id": "skill_pg", "name": "PostgreSQL", "category": "database", "usage_level": "used_in_project", "evidence_ids": ["ev_exp_fact", "ev_project_fact", "ev_skills"]},
            {"skill_id": "skill_git", "name": "Git", "category": "tool", "usage_level": "mentioned", "evidence_ids": ["ev_skills"]},
        ],
        "other_facts": [],
        "evidence": [
            {"evidence_id": item[0], "source_excerpt": item[1], "source_section": item[2], "fact_type": item[3], "source_order": index}
            for index, item in enumerate(evidence)
        ],
        "normalization_warnings": [],
    }


def resume_payload() -> dict:
    return {
        "schema_version": "1.0",
        "target_company": "目标公司",
        "target_role": "Python 后端开发",
        "jd_keywords_used": ["Python", "FastAPI"],
        "summary": {
            "text": "具备 Python 后端项目与实习经验，使用 FastAPI 和 PostgreSQL 完成业务开发。",
            "fact_ids": ["fact_exp", "fact_project"],
            "evidence_ids": ["ev_exp_fact", "ev_project_fact"],
            "priority": 95,
        },
        "skill_groups": [
            {
                "name": "后端技术",
                "skills": [
                    {"source_skill_id": "skill_python", "name": "Python", "evidence_ids": ["ev_skills"], "priority": 100},
                    {"source_skill_id": "skill_fastapi", "name": "FastAPI", "evidence_ids": ["ev_exp_fact"], "priority": 95},
                    {"source_skill_id": "skill_pg", "name": "PostgreSQL", "evidence_ids": ["ev_project_fact"], "priority": 90},
                ],
            }
        ],
        "experiences": [
            {
                "source_experience_id": "exp_1",
                "company": "示例科技有限公司",
                "role": "Python 开发实习生",
                "start_date": "2024.07",
                "end_date": "2024.10",
                "location": None,
                "priority": 95,
                "bullets": [
                    {
                        "bullet_id": "bullet_exp_1",
                        "text": "参与订单接口开发，使用 Python、FastAPI 与 PostgreSQL，将平均响应时间优化到 120ms。",
                        "responsibility_level": "participated",
                        "fact_ids": ["fact_exp"],
                        "evidence_ids": ["ev_exp_fact"],
                        "priority": 98,
                    }
                ],
            }
        ],
        "projects": [
            {
                "source_project_id": "project_1",
                "name": "校园活动管理系统",
                "role": None,
                "start_date": "2024.03",
                "end_date": "2024.06",
                "priority": 90,
                "bullets": [
                    {
                        "bullet_id": "bullet_project_1",
                        "text": "独立实现活动发布与报名功能，使用 Python 和 PostgreSQL。",
                        "responsibility_level": "owned",
                        "fact_ids": ["fact_project"],
                        "evidence_ids": ["ev_project", "ev_project_fact"],
                        "priority": 92,
                    }
                ],
            }
        ],
        "education": [
            {
                "source_education_id": "edu_1",
                "school": "示例大学",
                "degree": "本科",
                "major": "计算机科学与技术",
                "start_date": "2021.09",
                "end_date": "2025.06",
                "priority": 80,
                "details": [
                    {"text": "学习数据结构与数据库。", "fact_ids": ["fact_course"], "evidence_ids": ["ev_course"], "priority": 60}
                ],
            }
        ],
        "fact_warnings": [],
    }


@pytest.fixture
def raw_experience() -> str:
    return RAW_EXPERIENCE


@pytest.fixture
def candidate_profile() -> CandidateProfile:
    return CandidateProfile.model_validate(copy.deepcopy(candidate_payload()))


@pytest.fixture
def resume_document() -> ResumeDocument:
    return ResumeDocument.model_validate(copy.deepcopy(resume_payload()))

