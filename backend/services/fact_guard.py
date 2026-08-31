from __future__ import annotations

import copy
import re
import unicodedata
from collections.abc import Iterable

from app.errors import app_error
from app.models import (
    CandidateProfile,
    Correction,
    FactValue,
    ProfileFact,
    ResumeBullet,
    ResumeDocument,
)


RESPONSIBILITY_RANK = {
    "unspecified": 0,
    "assisted": 1,
    "participated": 2,
    "contributed": 3,
    "owned": 4,
    "led": 5,
}
RANK_RESPONSIBILITY = {rank: level for level, rank in RESPONSIBILITY_RANK.items()}
RESPONSIBILITY_WORDING = {
    "assisted": re.compile(r"(?:协助|辅助|配合|\bassisted\b|\bhelped\b)", re.IGNORECASE),
    "participated": re.compile(r"(?:参与|参建|协作|\bparticipated\b|\bcollaborated\b)", re.IGNORECASE),
    "contributed": re.compile(r"(?:承担|贡献|\bcontributed\b)", re.IGNORECASE),
    "owned": re.compile(r"(?:负责|独立|\bowned\b|\bowner\b)", re.IGNORECASE),
    "led": re.compile(r"(?:主导|牵头|带领|领导|统筹|领衔|\bled\b|\bspearheaded\b)", re.IGNORECASE),
}
CONTRIBUTION_ACTION = re.compile(
    r"(?:开发|实现|完成|交付|编写|优化|设计|搭建|构建|落地|维护|测试|分析|"
    r"\bdeveloped\b|\bimplemented\b|\bbuilt\b|\bdelivered\b|\boptimized\b)",
    re.IGNORECASE,
)
NEGATED_RESPONSIBILITY = re.compile(
    r"(?:(?:不|未|没有|并非|无)(?:曾经?)?(?:独立)?(?:负责|主导|牵头|带领|领导|统筹|领衔|承担)|"
    r"\b(?:did\s+not|didn't|not)\s+(?:lead|own|spearhead)\b)",
    re.IGNORECASE,
)
# Numbers embedded in an alphanumeric identifier (P95, HTTP2, Python3) are
# validated as the complete Latin token below. Starting a numeric match in the
# middle of such an identifier created false values such as ``95`` from P95.
NUMERIC_TOKEN = re.compile(r"(?<![A-Za-z0-9])\d+(?:[.,]\d+)?")
LATIN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[.+#/_-][A-Za-z0-9+#]+)*")
NON_TECH_LATIN = {
    "a",
    "an",
    "and",
    "as",
    "assisted",
    "at",
    "built",
    "by",
    "collaborated",
    "contributed",
    "developed",
    "designed",
    "experience",
    "for",
    "from",
    "helped",
    "implemented",
    "improved",
    "in",
    "into",
    "led",
    "of",
    "on",
    "optimized",
    "or",
    "owned",
    "participated",
    "project",
    "service",
    "system",
    "team",
    "the",
    "through",
    "to",
    "used",
    "using",
    "with",
    "work",
    # Numeric units are checked through NUMERIC_TOKEN rather than as technologies.
    "ms",
    "kb",
    "mb",
    "gb",
    "tb",
}
CATEGORY_HINTS = {
    "language": ("编程语言", "语言"),
    "framework": ("框架", "framework"),
    "library": ("库", "library"),
    "database": ("数据库", "database", "sql"),
    "middleware": ("中间件", "middleware"),
    "cloud": ("云", "cloud"),
    "devops": ("运维", "devops", "ci/cd"),
    "ai_data": ("人工智能", "机器学习", "数据", "ai", "ml"),
    "tool": ("工具", "tool"),
}


def normalize_source_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value)
    return re.sub(r"\s+", "", value).casefold()


def _canonical_scalar(value: str) -> str:
    """Normalize harmless display separators while preserving the actual value."""

    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(character for character in value if character.isalnum() or "\u3400" <= character <= "\u9fff")


def _numbers(value: str) -> set[str]:
    return {token.replace(",", "") for token in NUMERIC_TOKEN.findall(unicodedata.normalize("NFKC", value))}


def _implied_responsibility(value: str) -> int:
    value = NEGATED_RESPONSIBILITY.sub("", value)
    return max(
        (
            RESPONSIBILITY_RANK[level]
            for level, pattern in RESPONSIBILITY_WORDING.items()
            if pattern.search(value)
        ),
        default=RESPONSIBILITY_RANK["unspecified"],
    )


def _supported_responsibility(value: str) -> int:
    """Return the conservative responsibility level supported by source text."""

    value = NEGATED_RESPONSIBILITY.sub("", value)
    if RESPONSIBILITY_WORDING["led"].search(value):
        return RESPONSIBILITY_RANK["led"]
    if RESPONSIBILITY_WORDING["owned"].search(value):
        return RESPONSIBILITY_RANK["owned"]
    # Explicit limiting words take precedence over ordinary action verbs.
    if RESPONSIBILITY_WORDING["assisted"].search(value):
        return RESPONSIBILITY_RANK["assisted"]
    if RESPONSIBILITY_WORDING["participated"].search(value):
        return RESPONSIBILITY_RANK["participated"]
    if RESPONSIBILITY_WORDING["contributed"].search(value) or CONTRIBUTION_ACTION.search(value):
        return RESPONSIBILITY_RANK["contributed"]
    return RESPONSIBILITY_RANK["unspecified"]


def _longest_common_han_run(left: str, right: str) -> int:
    """Return a conservative lexical anchor length for Chinese claim/evidence text."""

    left_runs = re.findall(r"[\u3400-\u9fff]+", unicodedata.normalize("NFKC", left))
    right_runs = re.findall(r"[\u3400-\u9fff]+", unicodedata.normalize("NFKC", right))
    longest = 0
    for left_run in left_runs:
        for right_run in right_runs:
            previous = [0] * (len(right_run) + 1)
            for left_character in left_run:
                current = [0]
                for index, right_character in enumerate(right_run, start=1):
                    length = previous[index - 1] + 1 if left_character == right_character else 0
                    current.append(length)
                    longest = max(longest, length)
                previous = current
    return longest


def _claim_text_matches_evidence(claim: str, evidence: str) -> bool:
    claim_normalized = normalize_source_text(claim)
    evidence_normalized = normalize_source_text(evidence)
    shorter = min(len(claim_normalized), len(evidence_normalized))
    if shorter >= 4 and (claim_normalized in evidence_normalized or evidence_normalized in claim_normalized):
        return True
    if _longest_common_han_run(claim, evidence) >= 4:
        return True
    # A substantial Chinese claim needs a Chinese content anchor; a shared tool
    # name alone must not make an otherwise unrelated statement look supported.
    if len(re.findall(r"[\u3400-\u9fff]", claim)) >= 4:
        return False
    claim_latin = {token.casefold() for token in LATIN_TOKEN.findall(claim) if len(token) >= 2}
    evidence_latin = {token.casefold() for token in LATIN_TOKEN.findall(evidence)}
    return bool(claim_latin & evidence_latin)


def _skill_supported_by_text(skill_name: str, text: str) -> bool:
    def contains_phrase(value: str) -> bool:
        normalized_value = unicodedata.normalize("NFKC", value).casefold().strip()
        normalized_text = unicodedata.normalize("NFKC", text).casefold()
        if not normalized_value:
            return False
        # Latin technology names must match as complete names/phrases. A plain
        # substring check incorrectly treats GitHub/GitLab as evidence for Git.
        if re.search(r"[a-z]", normalized_value):
            escaped = re.escape(normalized_value).replace(r"\ ", r"\s+")
            return re.search(
                rf"(?<![a-z0-9]){escaped}(?![a-z0-9])",
                normalized_text,
                re.IGNORECASE,
            ) is not None
        return normalize_source_text(normalized_value) in normalize_source_text(normalized_text)

    if contains_phrase(skill_name):
        return True
    skill = normalize_source_text(skill_name)
    aliases = {
        "postgresql": ("postgres", "pgsql"),
        "node.js": ("nodejs",),
        "nodejs": ("node.js",),
    }
    return any(contains_phrase(alias) for alias in aliases.get(skill, ()))


def _technology_supported_by_text(skill, text: str, *, allow_category_hint: bool) -> bool:
    if _skill_supported_by_text(skill.name, text):
        return True
    if not allow_category_hint:
        return False
    normalized = normalize_source_text(text)
    return any(normalize_source_text(hint) in normalized for hint in CATEGORY_HINTS.get(skill.category, ()))


def _unique(values: Iterable[str], label: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for value in values:
        if not value or value in result:
            raise app_error("FACT_GUARD_FAILED", technical=f"duplicate or empty {label}: {value!r}")
        result[value] = value
    return result


def _fact_values(profile: CandidateProfile) -> Iterable[FactValue]:
    basic = profile.basic_info
    yield from (basic.name, basic.phone, basic.email, basic.location)
    for link in basic.links:
        yield FactValue(value=link.value, evidence_ids=link.evidence_ids)
    for item in profile.education:
        yield from (
            item.school,
            item.degree,
            item.major,
            item.start_date,
            item.end_date,
            item.location,
        )
    for item in profile.experiences:
        yield from (item.company, item.role, item.start_date, item.end_date, item.location)
    for item in profile.projects:
        yield from (item.name, item.role, item.start_date, item.end_date, item.context)


def _profile_facts(profile: CandidateProfile) -> Iterable[ProfileFact]:
    for item in profile.education:
        yield from item.details
    for item in profile.experiences:
        yield from item.facts
    for item in profile.projects:
        yield from item.facts
    yield from profile.other_facts


def enforce_conservative_responsibility(profile: CandidateProfile) -> CandidateProfile:
    """Return a copy whose AI metadata can only be downgraded by source evidence.

    Normalizers sometimes split one sentence such as "参与开发并优化" into a
    participation fact and an optimization fact, then label the latter as
    ``contributed``. Clamping metadata before generation keeps the explicit
    source qualifier authoritative without accepting strong wording: the
    subsequent validator still rejects text that says "负责" or "主导" when the
    clamped level is lower.
    """

    sanitized = profile.model_copy(deep=True)
    evidence = {item.evidence_id: item.source_excerpt for item in sanitized.evidence}

    def clamp(level: str, evidence_ids: list[str]) -> str:
        excerpts = [evidence[item] for item in evidence_ids if item in evidence]
        supported = _supported_responsibility(" ".join(excerpts))
        return RANK_RESPONSIBILITY[min(RESPONSIBILITY_RANK[level], supported)]

    for fact in _profile_facts(sanitized):
        fact.responsibility_level = clamp(fact.responsibility_level, fact.evidence_ids)  # type: ignore[assignment]
    for item in sanitized.experiences:
        item.responsibility_level = clamp(  # type: ignore[assignment]
            item.responsibility_level,
            item.responsibility_evidence_ids,
        )
    return sanitized


def validate_candidate_profile(profile: CandidateProfile, raw_experience: str) -> None:
    source = normalize_source_text(raw_experience)
    _unique((item.evidence_id for item in profile.evidence), "evidence id")
    evidence_map = {item.evidence_id: item for item in profile.evidence}
    _unique((item.skill_id for item in profile.skills), "skill id")
    skill_map = {item.skill_id: item for item in profile.skills}

    for evidence in profile.evidence:
        excerpt = normalize_source_text(evidence.source_excerpt)
        if not excerpt or excerpt not in source:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"evidence {evidence.evidence_id} is not an exact source excerpt",
            )

    profile_facts = list(_profile_facts(profile))
    _unique((item.fact_id for item in profile_facts), "fact id")
    fact_map = {item.fact_id: item for item in profile_facts}
    entity_ids = [item.education_id for item in profile.education]
    entity_ids += [item.experience_id for item in profile.experiences]
    entity_ids += [item.project_id for item in profile.projects]
    _unique(entity_ids, "entity id")

    def require_evidence(ids: list[str], label: str, *, allow_empty: bool = False) -> list[str]:
        if not ids and not allow_empty:
            raise app_error("FACT_GUARD_FAILED", technical=f"{label} has no evidence")
        unknown = set(ids) - evidence_map.keys()
        if unknown:
            raise app_error("FACT_GUARD_FAILED", technical=f"{label} unknown evidence: {sorted(unknown)}")
        return [evidence_map[item].source_excerpt for item in ids]

    for index, fact_value in enumerate(_fact_values(profile)):
        excerpts = require_evidence(
            fact_value.evidence_ids,
            f"fact value {index}",
            allow_empty=fact_value.value is None,
        )
        if fact_value.value is not None:
            value = _canonical_scalar(fact_value.value)
            if not value or any(value not in _canonical_scalar(excerpt) for excerpt in excerpts):
                raise app_error(
                    "FACT_GUARD_FAILED",
                    technical=f"fact value {index} is not supported by each cited evidence excerpt",
                )
    for item in profile.skills:
        excerpts = require_evidence(item.evidence_ids, f"skill {item.skill_id}")
        if any(not _skill_supported_by_text(item.name, excerpt) for excerpt in excerpts):
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"skill {item.skill_id} cites evidence that does not contain {item.name!r}",
            )
    for item in fact_map.values():
        excerpts = require_evidence(item.evidence_ids, f"fact {item.fact_id}")
        unknown_skills = set(item.technology_skill_ids) - skill_map.keys()
        if unknown_skills:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"fact {item.fact_id} unknown skills: {sorted(unknown_skills)}",
            )
        if any(not _claim_text_matches_evidence(item.text, excerpt) for excerpt in excerpts):
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"fact {item.fact_id} cites an unrelated evidence excerpt",
            )
        evidence_text = " ".join(excerpts)
        for skill_id in item.technology_skill_ids:
            if not _technology_supported_by_text(skill_map[skill_id], evidence_text, allow_category_hint=True):
                raise app_error(
                    "FACT_GUARD_FAILED",
                    technical=f"fact {item.fact_id} technology {skill_map[skill_id].name!r} is unsupported",
                )
        evidence_numbers = _numbers(evidence_text)
        declared_numbers = (
            set().union(*(_numbers(value) for value in item.quantitative_values))
            if item.quantitative_values
            else set()
        )
        if declared_numbers - evidence_numbers:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"fact {item.fact_id} has unsupported quantitative values: {sorted(declared_numbers - evidence_numbers)}",
            )
        declared_rank = RESPONSIBILITY_RANK[item.responsibility_level]
        if _implied_responsibility(item.text) > declared_rank:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"fact {item.fact_id} understates responsibility metadata",
            )
        if declared_rank > _supported_responsibility(evidence_text):
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"fact {item.fact_id} responsibility is unsupported by evidence",
            )
    for item in profile.experiences:
        excerpts = require_evidence(
            item.responsibility_evidence_ids,
            f"experience {item.experience_id} responsibility",
            allow_empty=item.responsibility_level == "unspecified",
        )
        if RESPONSIBILITY_RANK[item.responsibility_level] > _supported_responsibility(" ".join(excerpts)):
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"experience {item.experience_id} responsibility is unsupported by evidence",
            )
    for item in profile.projects:
        unknown_skills = set(item.technology_skill_ids) - skill_map.keys()
        if unknown_skills:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"project {item.project_id} unknown skills: {sorted(unknown_skills)}",
            )


def validate_resume_against_profile(resume: ResumeDocument, profile: CandidateProfile) -> None:
    evidence_map = {item.evidence_id: item for item in profile.evidence}
    facts = {item.fact_id: item for item in _profile_facts(profile)}
    skills = {item.skill_id: item for item in profile.skills}
    experiences = {item.experience_id: item for item in profile.experiences}
    projects = {item.project_id: item for item in profile.projects}
    education = {item.education_id: item for item in profile.education}

    if any(warning.blocking for warning in resume.fact_warnings):
        raise app_error("FACT_GUARD_FAILED", technical="generator reported a blocking fact warning")

    def require_refs(
        fact_ids: list[str],
        evidence_ids: list[str],
        label: str,
        *,
        allowed_fact_ids: set[str] | None = None,
    ) -> list[ProfileFact]:
        if not fact_ids or not evidence_ids:
            raise app_error("FACT_GUARD_FAILED", technical=f"{label} has no fact/evidence references")
        missing_facts = set(fact_ids) - facts.keys()
        missing_evidence = set(evidence_ids) - evidence_map.keys()
        if missing_facts or missing_evidence:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"{label} missing refs facts={sorted(missing_facts)} evidence={sorted(missing_evidence)}",
            )
        if allowed_fact_ids is not None and (outside := set(fact_ids) - allowed_fact_ids):
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"{label} references facts outside its source entity: {sorted(outside)}",
            )
        source_facts = [facts[fact_id] for fact_id in fact_ids]
        fact_evidence = {evidence_id for fact in source_facts for evidence_id in fact.evidence_ids}
        if unlinked := set(evidence_ids) - fact_evidence:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"{label} cites evidence not linked to its facts: {sorted(unlinked)}",
            )
        return source_facts

    def check_claim(
        text: str,
        fact_ids: list[str],
        evidence_ids: list[str],
        label: str,
        *,
        allowed_fact_ids: set[str] | None = None,
    ) -> tuple[list[ProfileFact], int]:
        source_facts = require_refs(
            fact_ids,
            evidence_ids,
            label,
            allowed_fact_ids=allowed_fact_ids,
        )
        evidence_text = " ".join(evidence_map[item].source_excerpt for item in evidence_ids)
        safe_rank = min(RESPONSIBILITY_RANK[fact.responsibility_level] for fact in source_facts)
        if _implied_responsibility(text) > safe_rank:
            raise app_error("FACT_GUARD_FAILED", technical=f"responsibility wording inflation in {label}")

        source_skill_ids = {skill_id for fact in source_facts for skill_id in fact.technology_skill_ids}
        for skill_id, skill in skills.items():
            if not _skill_supported_by_text(skill.name, text):
                continue
            if skill_id not in source_skill_ids:
                raise app_error(
                    "FACT_GUARD_FAILED",
                    technical=f"technology {skill.name!r} is not linked to facts for {label}",
                )
            if not any(
                _technology_supported_by_text(
                    skill,
                    evidence_map[evidence_id].source_excerpt,
                    allow_category_hint=False,
                )
                for evidence_id in evidence_ids
            ):
                raise app_error(
                    "FACT_GUARD_FAILED",
                    technical=f"technology {skill.name!r} lacks cited evidence for {label}",
                )

        evidence_normalized = normalize_source_text(evidence_text)
        for token in LATIN_TOKEN.findall(text):
            normalized_token = normalize_source_text(token)
            if normalized_token in NON_TECH_LATIN or len(normalized_token) == 1:
                continue
            if normalized_token not in evidence_normalized:
                raise app_error(
                    "FACT_GUARD_FAILED",
                    technical=f"unsupported technical token {token!r} in {label}",
                )

        generated_numbers = _numbers(text)
        evidence_numbers = _numbers(evidence_text)
        fact_numbers = set().union(
            *(_numbers(value) for fact in source_facts for value in fact.quantitative_values)
        )
        unsupported_numbers = (generated_numbers - evidence_numbers) | (generated_numbers - fact_numbers)
        if unsupported_numbers:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"unsupported numeric values in {label}: {sorted(unsupported_numbers)}",
            )
        return source_facts, safe_rank

    if resume.summary.text.strip():
        check_claim(resume.summary.text, resume.summary.fact_ids, resume.summary.evidence_ids, "summary")
    elif resume.summary.fact_ids or resume.summary.evidence_ids:
        raise app_error("FACT_GUARD_FAILED", technical="empty summary retains fact references")
    for group in resume.skill_groups:
        for skill in group.skills:
            source = skills.get(skill.source_skill_id)
            if source is None or normalize_source_text(skill.name) != normalize_source_text(source.name):
                raise app_error("FACT_GUARD_FAILED", technical=f"unsupported skill {skill.name!r}")
            unknown = set(skill.evidence_ids) - evidence_map.keys()
            outside_source = set(skill.evidence_ids) - set(source.evidence_ids)
            if not skill.evidence_ids or unknown or outside_source:
                raise app_error("FACT_GUARD_FAILED", technical=f"skill {skill.name!r} evidence mismatch")
            if any(
                not _technology_supported_by_text(
                    source,
                    evidence_map[evidence_id].source_excerpt,
                    allow_category_hint=False,
                )
                for evidence_id in skill.evidence_ids
            ):
                raise app_error("FACT_GUARD_FAILED", technical=f"skill {skill.name!r} cites unrelated evidence")

    def same(actual: str | None, expected: FactValue, label: str) -> None:
        if (actual or None) != (expected.value or None):
            raise app_error("FACT_GUARD_FAILED", technical=f"immutable field changed: {label}")

    def check_bullet(bullet: ResumeBullet, label: str, allowed_fact_ids: set[str]) -> None:
        _, maximum_safe = check_claim(
            bullet.text,
            bullet.fact_ids,
            bullet.evidence_ids,
            label,
            allowed_fact_ids=allowed_fact_ids,
        )
        if RESPONSIBILITY_RANK[bullet.responsibility_level] > maximum_safe:
            raise app_error("FACT_GUARD_FAILED", technical=f"responsibility inflation in {label}")
        if _implied_responsibility(bullet.text) > RESPONSIBILITY_RANK[bullet.responsibility_level]:
            raise app_error(
                "FACT_GUARD_FAILED",
                technical=f"{label} understates responsibility metadata",
            )

    for item in resume.experiences:
        source = experiences.get(item.source_experience_id)
        if source is None:
            raise app_error("FACT_GUARD_FAILED", technical="fabricated experience")
        same(item.company, source.company, "experience.company")
        same(item.role, source.role, "experience.role")
        same(item.start_date, source.start_date, "experience.start_date")
        same(item.end_date, source.end_date, "experience.end_date")
        same(item.location, source.location, "experience.location")
        allowed_fact_ids = {fact.fact_id for fact in source.facts}
        for bullet in item.bullets:
            check_bullet(bullet, f"experience bullet {bullet.bullet_id}", allowed_fact_ids)

    for item in resume.projects:
        source = projects.get(item.source_project_id)
        if source is None:
            raise app_error("FACT_GUARD_FAILED", technical="fabricated project")
        same(item.name, source.name, "project.name")
        same(item.role, source.role, "project.role")
        same(item.start_date, source.start_date, "project.start_date")
        same(item.end_date, source.end_date, "project.end_date")
        allowed_fact_ids = {fact.fact_id for fact in source.facts}
        for bullet in item.bullets:
            check_bullet(bullet, f"project bullet {bullet.bullet_id}", allowed_fact_ids)

    for item in resume.education:
        source = education.get(item.source_education_id)
        if source is None:
            raise app_error("FACT_GUARD_FAILED", technical="fabricated education")
        same(item.school, source.school, "education.school")
        same(item.degree, source.degree, "education.degree")
        same(item.major, source.major, "education.major")
        same(item.start_date, source.start_date, "education.start_date")
        same(item.end_date, source.end_date, "education.end_date")
        allowed_fact_ids = {fact.fact_id for fact in source.details}
        for detail in item.details:
            check_claim(
                detail.text,
                detail.fact_ids,
                detail.evidence_ids,
                "education detail",
                allowed_fact_ids=allowed_fact_ids,
            )


def apply_corrections(resume: ResumeDocument, corrections: list[Correction]) -> ResumeDocument:
    """Apply only schema-safe text replacements and list-item removals."""

    payload = copy.deepcopy(resume.model_dump(mode="json"))
    pointers = [item.json_pointer for item in corrections]
    if len(set(pointers)) != len(pointers):
        raise app_error("FACT_GUARD_FAILED", technical="duplicate correction path")

    replacements = [item for item in corrections if item.action == "replace"]
    removals = [item for item in corrections if item.action == "remove"]
    try:
        removals.sort(
            key=lambda item: (
                item.json_pointer.rsplit("/", 1)[0],
                -int(item.json_pointer.rsplit("/", 1)[1]),
            )
        )
    except (ValueError, IndexError):
        raise app_error("FACT_GUARD_FAILED", technical="remove correction index invalid") from None

    for correction in [*replacements, *removals]:
        parts = [part.replace("~1", "/").replace("~0", "~") for part in correction.json_pointer.split("/")[1:]]
        if not parts or any(part in {"", ".."} for part in parts):
            raise app_error("FACT_GUARD_FAILED", technical="invalid correction JSON pointer")
        parent: object = payload
        for part in parts[:-1]:
            try:
                parent = parent[int(part)] if isinstance(parent, list) else parent[part]  # type: ignore[index]
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise app_error("FACT_GUARD_FAILED", technical="correction path not found") from exc
        leaf = parts[-1]
        if correction.action == "replace":
            if correction.replacement_text is None or leaf != "text" or not isinstance(parent, dict):
                raise app_error("FACT_GUARD_FAILED", technical="unsafe correction replacement")
            parent[leaf] = correction.replacement_text
        else:
            if not isinstance(parent, list):
                raise app_error("FACT_GUARD_FAILED", technical="remove correction must target a list item")
            try:
                del parent[int(leaf)]
            except (IndexError, ValueError) as exc:
                raise app_error("FACT_GUARD_FAILED", technical="remove correction index invalid") from exc
    return ResumeDocument.model_validate(payload)
