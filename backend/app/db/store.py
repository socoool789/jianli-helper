from __future__ import annotations

import json
import math
import sqlite3
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import MAX_PREVIEW_SCALE, MIN_PREVIEW_SCALE
from app.db.connection import SQLiteDatabase
from app.db.errors import (
    InvalidStateTransitionError,
    LockedRecordError,
    RecordNotFoundError,
    RevisionConflictError,
)
from app.db.schema import initialize_schema, read_schema_version
from app.domain.models import (
    AIArtifactRecord,
    AITaskRecord,
    ArtifactKind,
    CandidateProfileRecord,
    JobAnalysisRecord,
    MaterialRecord,
    MaterialType,
    ResumeBlockRecord,
    ResumeRecord,
    ResumeSectionRecord,
    ResumeStrategyRecord,
    ResumeVersionRecord,
    StrategyState,
    TargetJobRecord,
    TaskState,
)


_UNSET = object()


def _new_id() -> str:
    return str(uuid.uuid4())


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _load_object(value: str) -> dict[str, Any]:
    payload = json.loads(value)
    if not isinstance(payload, dict):
        raise ValueError("persisted JSON value must be an object")
    return payload


def _load_list(value: str) -> list[Any]:
    payload = json.loads(value)
    if not isinstance(payload, list):
        raise ValueError("persisted JSON value must be an array")
    return payload


class WorkbenchStore:
    """Transactional SQLite persistence for the local resume workbench.

    Connections are short-lived and never shared across worker threads. Every
    mutable aggregate carries an integer revision used for optimistic writes.
    """

    def __init__(self, path: Path, *, busy_timeout_ms: int = 5_000) -> None:
        self.database = SQLiteDatabase(path, busy_timeout_ms=busy_timeout_ms)
        initialize_schema(self.database)

    @property
    def path(self) -> Path:
        return self.database.path

    def schema_version(self) -> int:
        with self.database.connection() as connection:
            return read_schema_version(connection)

    # Workspace settings

    def get_workspace_settings(self) -> dict[str, Any] | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT output_dir, target_pages, preview_scale, updated_at "
                "FROM workspace_settings WHERE settings_id = 1"
            ).fetchone()
        if row is None:
            return None
        return {
            "output_dir": str(row["output_dir"]),
            "target_pages": int(row["target_pages"]),
            "preview_scale": float(row["preview_scale"]),
            "updated_at": str(row["updated_at"]),
        }

    def save_workspace_settings(
        self,
        *,
        output_dir: str | Path,
        target_pages: int,
        preview_scale: float,
    ) -> dict[str, Any]:
        normalized_output_dir = str(output_dir).strip()
        if not normalized_output_dir:
            raise ValueError("output_dir must not be empty")
        if isinstance(target_pages, bool) or target_pages not in {1, 2, 3}:
            raise ValueError("target_pages must be 1, 2, or 3")
        if isinstance(preview_scale, bool) or not math.isfinite(preview_scale):
            raise ValueError("preview_scale must be a finite number")
        if not MIN_PREVIEW_SCALE <= preview_scale <= MAX_PREVIEW_SCALE:
            raise ValueError(
                f"preview_scale must be between {MIN_PREVIEW_SCALE} and {MAX_PREVIEW_SCALE}"
            )
        now = _utc_now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO workspace_settings(
                    settings_id, output_dir, target_pages, preview_scale, updated_at
                ) VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(settings_id) DO UPDATE SET
                    output_dir = excluded.output_dir,
                    target_pages = excluded.target_pages,
                    preview_scale = excluded.preview_scale,
                    updated_at = excluded.updated_at
                """,
                (normalized_output_dir, target_pages, preview_scale, now),
            )
        saved = self.get_workspace_settings()
        if saved is None:  # pragma: no cover - guarded by the transaction above
            raise RuntimeError("workspace settings were not persisted")
        return saved

    @staticmethod
    def _require_row(
        connection: sqlite3.Connection,
        table: str,
        id_column: str,
        record_id: str,
        entity: str,
    ) -> sqlite3.Row:
        row = connection.execute(
            f"SELECT * FROM {table} WHERE {id_column} = ?",  # noqa: S608 - identifiers are constants
            (record_id,),
        ).fetchone()
        if row is None:
            raise RecordNotFoundError(entity, record_id)
        return row

    @classmethod
    def _require_revision(
        cls,
        connection: sqlite3.Connection,
        table: str,
        id_column: str,
        record_id: str,
        expected_revision: int,
        entity: str,
    ) -> sqlite3.Row:
        row = cls._require_row(connection, table, id_column, record_id, entity)
        actual = int(row["revision"])
        if actual != expected_revision:
            raise RevisionConflictError(entity, record_id, expected_revision, actual)
        return row

    # Profiles

    def create_profile(
        self,
        basic_info: Mapping[str, Any],
        *,
        raw_source_text: str | None = None,
        profile_id: str | None = None,
    ) -> CandidateProfileRecord:
        record_id = profile_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO profiles(
                    profile_id, basic_info_json, raw_source_text, revision, created_at, updated_at
                ) VALUES (?, ?, ?, 1, ?, ?)
                """,
                (record_id, _dump_json(dict(basic_info)), raw_source_text, now, now),
            )
        return self.get_profile(record_id)

    def get_profile(self, profile_id: str) -> CandidateProfileRecord:
        with self.database.connection() as connection:
            row = self._require_row(connection, "profiles", "profile_id", profile_id, "profile")
        return self._profile_from_row(row)

    def list_profiles(self) -> list[CandidateProfileRecord]:
        with self.database.connection() as connection:
            rows = connection.execute("SELECT * FROM profiles ORDER BY updated_at DESC").fetchall()
        return [self._profile_from_row(row) for row in rows]

    def update_profile(
        self,
        profile_id: str,
        *,
        expected_revision: int,
        basic_info: Mapping[str, Any] | None = None,
        raw_source_text: str | None | object = _UNSET,
    ) -> CandidateProfileRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "profiles", "profile_id", profile_id, expected_revision, "profile"
            )
            encoded_basic = (
                current["basic_info_json"] if basic_info is None else _dump_json(dict(basic_info))
            )
            source = current["raw_source_text"] if raw_source_text is _UNSET else raw_source_text
            connection.execute(
                """
                UPDATE profiles
                   SET basic_info_json = ?, raw_source_text = ?, revision = revision + 1, updated_at = ?
                 WHERE profile_id = ? AND revision = ?
                """,
                (encoded_basic, source, now, profile_id, expected_revision),
            )
            self._mark_profile_dependents_stale(connection, profile_id, now)
        return self.get_profile(profile_id)

    def delete_profile(self, profile_id: str, *, expected_revision: int) -> None:
        with self.database.transaction() as connection:
            self._require_revision(
                connection, "profiles", "profile_id", profile_id, expected_revision, "profile"
            )
            connection.execute("DELETE FROM profiles WHERE profile_id = ?", (profile_id,))

    def apply_profile_import(
        self,
        profile_id: str,
        *,
        expected_revision: int,
        basic_info: Mapping[str, Any],
        raw_source_text: str,
        materials: Sequence[Mapping[str, Any]],
    ) -> CandidateProfileRecord:
        """Atomically update a profile and append one validated import batch."""

        prepared: list[dict[str, Any]] = []
        for index, item in enumerate(materials):
            prepared.append(
                {
                    "material_id": str(item.get("material_id") or _new_id()),
                    "material_type": MaterialType(item.get("material_type", "other")).value,
                    "title": str(item.get("title") or f"导入素材 {index + 1}").strip(),
                    "payload": dict(item.get("payload", {})),
                    "enabled": int(bool(item.get("enabled", True))),
                    "order_index": int(item.get("order_index", index)),
                }
            )
        now = _utc_now()
        with self.database.transaction() as connection:
            self._require_revision(
                connection,
                "profiles",
                "profile_id",
                profile_id,
                expected_revision,
                "profile",
            )
            connection.execute(
                """
                UPDATE profiles
                   SET basic_info_json = ?, raw_source_text = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE profile_id = ? AND revision = ?
                """,
                (
                    _dump_json(dict(basic_info)),
                    raw_source_text,
                    now,
                    profile_id,
                    expected_revision,
                ),
            )
            for item in prepared:
                connection.execute(
                    """
                    INSERT INTO materials(
                        material_id, profile_id, material_type, title, payload_json,
                        enabled, order_index, revision, archived_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, NULL, ?, ?)
                    """,
                    (
                        item["material_id"],
                        profile_id,
                        item["material_type"],
                        item["title"],
                        _dump_json(item["payload"]),
                        item["enabled"],
                        item["order_index"],
                        now,
                        now,
                    ),
                )
            self._mark_profile_dependents_stale(connection, profile_id, now)
        return self.get_profile(profile_id)

    # Materials

    def create_material(
        self,
        profile_id: str,
        material_type: MaterialType | str,
        title: str,
        payload: Mapping[str, Any],
        *,
        enabled: bool = True,
        order_index: int = 0,
        material_id: str | None = None,
    ) -> MaterialRecord:
        record_id = material_id or _new_id()
        value_type = MaterialType(material_type).value
        now = _utc_now()
        with self.database.transaction() as connection:
            self._require_row(connection, "profiles", "profile_id", profile_id, "profile")
            connection.execute(
                """
                INSERT INTO materials(
                    material_id, profile_id, material_type, title, payload_json,
                    enabled, order_index, revision, archived_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, NULL, ?, ?)
                """,
                (
                    record_id,
                    profile_id,
                    value_type,
                    title.strip(),
                    _dump_json(dict(payload)),
                    int(enabled),
                    order_index,
                    now,
                    now,
                ),
            )
            self._bump_profile(connection, profile_id, now)
            self._mark_profile_dependents_stale(connection, profile_id, now)
        return self.get_material(record_id)

    def get_material(self, material_id: str) -> MaterialRecord:
        with self.database.connection() as connection:
            row = self._require_row(connection, "materials", "material_id", material_id, "material")
        return self._material_from_row(row)

    def list_materials(
        self,
        profile_id: str,
        *,
        include_archived: bool = False,
    ) -> list[MaterialRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "profiles", "profile_id", profile_id, "profile")
            where = "profile_id = ?" if include_archived else "profile_id = ? AND archived_at IS NULL"
            rows = connection.execute(
                f"SELECT * FROM materials WHERE {where} ORDER BY order_index, created_at",  # noqa: S608
                (profile_id,),
            ).fetchall()
        return [self._material_from_row(row) for row in rows]

    def update_material(
        self,
        material_id: str,
        *,
        expected_revision: int,
        title: str | None = None,
        payload: Mapping[str, Any] | None = None,
        enabled: bool | None = None,
        order_index: int | None = None,
    ) -> MaterialRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "materials", "material_id", material_id, expected_revision, "material"
            )
            connection.execute(
                """
                UPDATE materials
                   SET title = ?, payload_json = ?, enabled = ?, order_index = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE material_id = ? AND revision = ?
                """,
                (
                    current["title"] if title is None else title.strip(),
                    current["payload_json"] if payload is None else _dump_json(dict(payload)),
                    current["enabled"] if enabled is None else int(enabled),
                    current["order_index"] if order_index is None else order_index,
                    now,
                    material_id,
                    expected_revision,
                ),
            )
            self._bump_profile(connection, str(current["profile_id"]), now)
            self._mark_profile_dependents_stale(
                connection, str(current["profile_id"]), now
            )
        return self.get_material(material_id)

    def archive_material(
        self,
        material_id: str,
        *,
        expected_revision: int,
        archived: bool = True,
    ) -> MaterialRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "materials", "material_id", material_id, expected_revision, "material"
            )
            connection.execute(
                """
                UPDATE materials
                   SET archived_at = ?, revision = revision + 1, updated_at = ?
                 WHERE material_id = ? AND revision = ?
                """,
                (now if archived else None, now, material_id, expected_revision),
            )
            self._bump_profile(connection, str(current["profile_id"]), now)
            self._mark_profile_dependents_stale(
                connection, str(current["profile_id"]), now
            )
        return self.get_material(material_id)

    def delete_material(self, material_id: str, *, expected_revision: int) -> None:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "materials", "material_id", material_id, expected_revision, "material"
            )
            references = connection.execute(
                "SELECT block_id, source_material_ids_json FROM resume_blocks"
            ).fetchall()
            for reference in references:
                if material_id in _load_list(reference["source_material_ids_json"]):
                    raise ValueError("material is referenced by a resume block; archive it instead")
            profile_id = str(current["profile_id"])
            connection.execute("DELETE FROM materials WHERE material_id = ?", (material_id,))
            self._bump_profile(connection, profile_id, now)
            self._mark_profile_dependents_stale(connection, profile_id, now)

    # Target jobs and analyses

    def create_target_job(
        self,
        profile_id: str,
        jd_text: str,
        *,
        company: str | None = None,
        role: str | None = None,
        target_job_id: str | None = None,
    ) -> TargetJobRecord:
        if not jd_text.strip():
            raise ValueError("jd_text must not be empty")
        record_id = target_job_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            self._require_row(connection, "profiles", "profile_id", profile_id, "profile")
            connection.execute(
                """
                INSERT INTO target_jobs(
                    target_job_id, profile_id, company, role, jd_text,
                    revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (record_id, profile_id, company, role, jd_text.strip(), now, now),
            )
        return self.get_target_job(record_id)

    def get_target_job(self, target_job_id: str) -> TargetJobRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
        return self._target_job_from_row(row)

    def list_target_jobs(self, profile_id: str) -> list[TargetJobRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "profiles", "profile_id", profile_id, "profile")
            rows = connection.execute(
                "SELECT * FROM target_jobs WHERE profile_id = ? ORDER BY updated_at DESC",
                (profile_id,),
            ).fetchall()
        return [self._target_job_from_row(row) for row in rows]

    def update_target_job(
        self,
        target_job_id: str,
        *,
        expected_revision: int,
        company: str | None | object = _UNSET,
        role: str | None | object = _UNSET,
        jd_text: str | None = None,
    ) -> TargetJobRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "target_jobs",
                "target_job_id",
                target_job_id,
                expected_revision,
                "target_job",
            )
            next_jd = current["jd_text"] if jd_text is None else jd_text.strip()
            if not next_jd:
                raise ValueError("jd_text must not be empty")
            connection.execute(
                """
                UPDATE target_jobs
                   SET company = ?, role = ?, jd_text = ?, revision = revision + 1, updated_at = ?
                 WHERE target_job_id = ? AND revision = ?
                """,
                (
                    current["company"] if company is _UNSET else company,
                    current["role"] if role is _UNSET else role,
                    next_jd,
                    now,
                    target_job_id,
                    expected_revision,
                ),
            )
            connection.execute(
                """
                UPDATE resume_strategies
                   SET state = 'stale', revision = revision + 1, updated_at = ?
                 WHERE target_job_id = ? AND state != 'stale'
                """,
                (now, target_job_id),
            )
            connection.execute(
                "UPDATE job_analyses SET stale = 1 WHERE target_job_id = ?",
                (target_job_id,),
            )
        return self.get_target_job(target_job_id)

    def delete_target_job(self, target_job_id: str, *, expected_revision: int) -> None:
        with self.database.transaction() as connection:
            self._require_revision(
                connection,
                "target_jobs",
                "target_job_id",
                target_job_id,
                expected_revision,
                "target_job",
            )
            connection.execute(
                "DELETE FROM target_jobs WHERE target_job_id = ?", (target_job_id,)
            )

    def create_job_analysis(
        self,
        target_job_id: str,
        profile_revision: int,
        payload: Mapping[str, Any],
        *,
        analysis_id: str | None = None,
    ) -> JobAnalysisRecord:
        if profile_revision < 1:
            raise ValueError("profile_revision must be positive")
        record_id = analysis_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            job = self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            profile = self._require_row(
                connection, "profiles", "profile_id", job["profile_id"], "profile"
            )
            if int(profile["revision"]) != profile_revision:
                raise RevisionConflictError(
                    "profile",
                    str(profile["profile_id"]),
                    profile_revision,
                    int(profile["revision"]),
                )
            connection.execute(
                "UPDATE job_analyses SET stale = 1 WHERE target_job_id = ? AND stale = 0",
                (target_job_id,),
            )
            connection.execute(
                """
                INSERT INTO job_analyses(
                    analysis_id, target_job_id, profile_revision, target_job_revision,
                    payload_json, stale, created_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    record_id,
                    target_job_id,
                    profile_revision,
                    int(job["revision"]),
                    _dump_json(dict(payload)),
                    now,
                ),
            )
            connection.execute(
                """
                UPDATE resume_strategies
                   SET state = 'stale', revision = revision + 1, updated_at = ?
                 WHERE target_job_id = ? AND state != 'stale'
                """,
                (now, target_job_id),
            )
        return self.get_job_analysis(record_id)

    def get_job_analysis(self, analysis_id: str) -> JobAnalysisRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "job_analyses", "analysis_id", analysis_id, "job_analysis"
            )
        return self._analysis_from_row(row)

    def list_job_analyses(self, target_job_id: str) -> list[JobAnalysisRecord]:
        with self.database.connection() as connection:
            self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            rows = connection.execute(
                "SELECT * FROM job_analyses WHERE target_job_id = ? ORDER BY created_at DESC",
                (target_job_id,),
            ).fetchall()
        return [self._analysis_from_row(row) for row in rows]

    def latest_job_analysis(self, target_job_id: str) -> JobAnalysisRecord | None:
        with self.database.connection() as connection:
            self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            row = connection.execute(
                """
                SELECT * FROM job_analyses
                 WHERE target_job_id = ?
                 ORDER BY created_at DESC, rowid DESC
                 LIMIT 1
                """,
                (target_job_id,),
            ).fetchone()
        return self._analysis_from_row(row) if row is not None else None

    def latest_current_job_analysis(self, target_job_id: str) -> JobAnalysisRecord | None:
        with self.database.connection() as connection:
            self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            row = connection.execute(
                """
                SELECT * FROM job_analyses
                 WHERE target_job_id = ? AND stale = 0
                 ORDER BY created_at DESC, rowid DESC
                 LIMIT 1
                """,
                (target_job_id,),
            ).fetchone()
        return self._analysis_from_row(row) if row is not None else None

    # Strategies

    def create_resume_strategy(
        self,
        target_job_id: str,
        analysis_id: str,
        payload: Mapping[str, Any],
        *,
        state: StrategyState | str = StrategyState.DRAFT,
        strategy_id: str | None = None,
    ) -> ResumeStrategyRecord:
        record_id = strategy_id or _new_id()
        strategy_state = StrategyState(state).value
        now = _utc_now()
        with self.database.transaction() as connection:
            analysis = self._require_row(
                connection, "job_analyses", "analysis_id", analysis_id, "job_analysis"
            )
            if analysis["target_job_id"] != target_job_id:
                raise ValueError("analysis does not belong to target job")
            if bool(analysis["stale"]):
                raise InvalidStateTransitionError(
                    "job_analysis", analysis_id, "stale", "current"
                )
            job = self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            profile = self._require_row(
                connection, "profiles", "profile_id", str(job["profile_id"]), "profile"
            )
            if int(analysis["target_job_revision"]) != int(job["revision"]):
                raise RevisionConflictError(
                    "target_job",
                    target_job_id,
                    int(analysis["target_job_revision"]),
                    int(job["revision"]),
                )
            if int(analysis["profile_revision"]) != int(profile["revision"]):
                raise RevisionConflictError(
                    "profile",
                    str(profile["profile_id"]),
                    int(analysis["profile_revision"]),
                    int(profile["revision"]),
                )
            connection.execute(
                """
                INSERT INTO resume_strategies(
                    strategy_id, target_job_id, analysis_id, state, payload_json,
                    revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record_id,
                    target_job_id,
                    analysis_id,
                    strategy_state,
                    _dump_json(dict(payload)),
                    now,
                    now,
                ),
            )
        return self.get_resume_strategy(record_id)

    def get_resume_strategy(self, strategy_id: str) -> ResumeStrategyRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "resume_strategies", "strategy_id", strategy_id, "resume_strategy"
            )
        return self._strategy_from_row(row)

    def list_resume_strategies(self, target_job_id: str) -> list[ResumeStrategyRecord]:
        with self.database.connection() as connection:
            self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            rows = connection.execute(
                """
                SELECT * FROM resume_strategies
                 WHERE target_job_id = ?
                 ORDER BY created_at DESC
                """,
                (target_job_id,),
            ).fetchall()
        return [self._strategy_from_row(row) for row in rows]

    def update_resume_strategy(
        self,
        strategy_id: str,
        payload: Mapping[str, Any],
        *,
        expected_revision: int,
    ) -> ResumeStrategyRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_strategies",
                "strategy_id",
                strategy_id,
                expected_revision,
                "resume_strategy",
            )
            if current["state"] == StrategyState.STALE.value:
                raise InvalidStateTransitionError(
                    "resume_strategy", strategy_id, current["state"], current["state"]
                )
            connection.execute(
                """
                UPDATE resume_strategies
                   SET payload_json = ?, state = 'draft', revision = revision + 1, updated_at = ?
                 WHERE strategy_id = ? AND revision = ?
                """,
                (_dump_json(dict(payload)), now, strategy_id, expected_revision),
            )
        return self.get_resume_strategy(strategy_id)

    def set_resume_strategy_state(
        self,
        strategy_id: str,
        state: StrategyState | str,
        *,
        expected_revision: int,
    ) -> ResumeStrategyRecord:
        target = StrategyState(state)
        allowed = {
            StrategyState.DRAFT: {StrategyState.CONFIRMED, StrategyState.STALE},
            StrategyState.CONFIRMED: {StrategyState.DRAFT, StrategyState.STALE},
            StrategyState.STALE: set(),
        }
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_strategies",
                "strategy_id",
                strategy_id,
                expected_revision,
                "resume_strategy",
            )
            source = StrategyState(current["state"])
            if target != source and target not in allowed[source]:
                raise InvalidStateTransitionError(
                    "resume_strategy", strategy_id, source.value, target.value
                )
            if target == source:
                return self._strategy_from_row(current)
            connection.execute(
                """
                UPDATE resume_strategies
                   SET state = ?, revision = revision + 1, updated_at = ?
                 WHERE strategy_id = ? AND revision = ?
                """,
                (target.value, now, strategy_id, expected_revision),
            )
        return self.get_resume_strategy(strategy_id)

    # Resumes, sections, and blocks

    def create_resume(
        self,
        profile_id: str,
        target_job_id: str,
        title: str,
        *,
        strategy_id: str | None = None,
        target_pages: int = 1,
        section_order: Sequence[str] = (),
        resume_id: str | None = None,
    ) -> ResumeRecord:
        if target_pages not in {1, 2, 3}:
            raise ValueError("target_pages must be 1, 2, or 3")
        record_id = resume_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            job = self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            if job["profile_id"] != profile_id:
                raise ValueError("target job does not belong to profile")
            if strategy_id is not None:
                strategy = self._require_row(
                    connection,
                    "resume_strategies",
                    "strategy_id",
                    strategy_id,
                    "resume_strategy",
                )
                if strategy["target_job_id"] != target_job_id:
                    raise ValueError("strategy does not belong to target job")
                if strategy["state"] != StrategyState.CONFIRMED.value:
                    raise InvalidStateTransitionError(
                        "resume_strategy",
                        strategy_id,
                        str(strategy["state"]),
                        StrategyState.CONFIRMED.value,
                    )
            connection.execute(
                """
                INSERT INTO resumes(
                    resume_id, profile_id, target_job_id, strategy_id, title,
                    target_pages, section_order_json, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record_id,
                    profile_id,
                    target_job_id,
                    strategy_id,
                    title.strip(),
                    target_pages,
                    _dump_json(list(section_order)),
                    now,
                    now,
                ),
            )
        return self.get_resume(record_id)

    def create_resume_aggregate(
        self,
        profile_id: str,
        target_job_id: str,
        title: str,
        sections: Sequence[Mapping[str, Any]],
        *,
        strategy_id: str,
        target_pages: int = 1,
        section_order: Sequence[str] = (),
        resume_id: str | None = None,
        initial_version_label: str = "AI 初稿 v1",
    ) -> tuple[ResumeRecord, ResumeVersionRecord]:
        """Create a complete generated resume and its first snapshot atomically."""

        if target_pages not in {1, 2, 3}:
            raise ValueError("target_pages must be 1, 2, or 3")
        record_id = resume_id or _new_id()
        now = _utc_now()
        version_id: str
        with self.database.transaction() as connection:
            job = self._require_row(
                connection, "target_jobs", "target_job_id", target_job_id, "target_job"
            )
            if job["profile_id"] != profile_id:
                raise ValueError("target job does not belong to profile")
            strategy = self._require_row(
                connection,
                "resume_strategies",
                "strategy_id",
                strategy_id,
                "resume_strategy",
            )
            if strategy["target_job_id"] != target_job_id:
                raise ValueError("strategy does not belong to target job")
            if strategy["state"] != StrategyState.CONFIRMED.value:
                raise InvalidStateTransitionError(
                    "resume_strategy", strategy_id, str(strategy["state"]), "resume"
                )
            connection.execute(
                """
                INSERT INTO resumes(
                    resume_id, profile_id, target_job_id, strategy_id, title,
                    target_pages, section_order_json, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record_id,
                    profile_id,
                    target_job_id,
                    strategy_id,
                    title.strip(),
                    target_pages,
                    _dump_json(list(section_order)),
                    now,
                    now,
                ),
            )
            known_section_ids: set[str] = set()
            for section_index, section in enumerate(sections):
                section_id = str(section.get("section_id") or _new_id())
                if section_id in known_section_ids:
                    raise ValueError("duplicate section_id")
                known_section_ids.add(section_id)
                connection.execute(
                    """
                    INSERT INTO resume_sections(
                        section_id, resume_id, section_type, title, order_index,
                        visible, locked, revision, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        section_id,
                        record_id,
                        str(section.get("section_type", "other")).strip(),
                        str(section.get("title", "其他信息")).strip(),
                        int(section.get("order_index", section_index)),
                        int(bool(section.get("visible", True))),
                        int(bool(section.get("locked", False))),
                        now,
                        now,
                    ),
                )
                inserted_blocks: set[str] = set()
                for block_index, block in enumerate(section.get("blocks", [])):
                    block_id = str(block.get("block_id") or _new_id())
                    if block_id in inserted_blocks:
                        raise ValueError("duplicate block_id")
                    parent_block_id = block.get("parent_block_id")
                    if parent_block_id is not None and str(parent_block_id) not in inserted_blocks:
                        raise ValueError("parent block must precede child in aggregate")
                    source_material_ids = list(block.get("source_material_ids", []))
                    self._validate_material_refs(connection, record_id, source_material_ids)
                    connection.execute(
                        """
                        INSERT INTO resume_blocks(
                            block_id, resume_id, section_id, parent_block_id, block_type,
                            content_json, order_index, locked, source_material_ids_json,
                            source_fact_ids_json, source_evidence_ids_json, revision,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                        """,
                        (
                            block_id,
                            record_id,
                            section_id,
                            parent_block_id,
                            str(block.get("block_type", "other")).strip(),
                            _dump_json(dict(block.get("content", {}))),
                            int(block.get("order_index", block_index)),
                            int(bool(block.get("locked", False))),
                            _dump_json(source_material_ids),
                            _dump_json(list(block.get("source_fact_ids", []))),
                            _dump_json(list(block.get("source_evidence_ids", []))),
                            now,
                            now,
                        ),
                    )
                    inserted_blocks.add(block_id)
            version_id = self._create_version_in_connection(
                connection,
                record_id,
                initial_version_label,
            )
        return self.get_resume(record_id), self.get_resume_version(version_id)

    def get_resume(self, resume_id: str) -> ResumeRecord:
        with self.database.connection() as connection:
            row = self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
        return self._resume_from_row(row)

    def list_resumes(
        self,
        *,
        profile_id: str | None = None,
        target_job_id: str | None = None,
    ) -> list[ResumeRecord]:
        clauses: list[str] = []
        parameters: list[str] = []
        if profile_id is not None:
            clauses.append("profile_id = ?")
            parameters.append(profile_id)
        if target_job_id is not None:
            clauses.append("target_job_id = ?")
            parameters.append(target_job_id)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.database.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM resumes{where} ORDER BY updated_at DESC",  # noqa: S608
                parameters,
            ).fetchall()
        return [self._resume_from_row(row) for row in rows]

    def update_resume(
        self,
        resume_id: str,
        *,
        expected_revision: int,
        title: str | None = None,
        strategy_id: str | None | object = _UNSET,
        target_pages: int | None = None,
        section_order: Sequence[str] | None = None,
    ) -> ResumeRecord:
        if target_pages is not None and target_pages not in {1, 2, 3}:
            raise ValueError("target_pages must be 1, 2, or 3")
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "resumes", "resume_id", resume_id, expected_revision, "resume"
            )
            next_strategy = current["strategy_id"] if strategy_id is _UNSET else strategy_id
            if next_strategy is not None:
                strategy = self._require_row(
                    connection,
                    "resume_strategies",
                    "strategy_id",
                    str(next_strategy),
                    "resume_strategy",
                )
                if strategy["target_job_id"] != current["target_job_id"]:
                    raise ValueError("strategy does not belong to resume target job")
            connection.execute(
                """
                UPDATE resumes
                   SET title = ?, strategy_id = ?, target_pages = ?, section_order_json = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE resume_id = ? AND revision = ?
                """,
                (
                    current["title"] if title is None else title.strip(),
                    next_strategy,
                    current["target_pages"] if target_pages is None else target_pages,
                    current["section_order_json"]
                    if section_order is None
                    else _dump_json(list(section_order)),
                    now,
                    resume_id,
                    expected_revision,
                ),
            )
        return self.get_resume(resume_id)

    def delete_resume(self, resume_id: str, *, expected_revision: int) -> None:
        with self.database.transaction() as connection:
            self._require_revision(
                connection, "resumes", "resume_id", resume_id, expected_revision, "resume"
            )
            connection.execute("DELETE FROM resumes WHERE resume_id = ?", (resume_id,))

    def create_resume_section(
        self,
        resume_id: str,
        section_type: str,
        title: str,
        *,
        order_index: int = 0,
        visible: bool = True,
        locked: bool = False,
        section_id: str | None = None,
    ) -> ResumeSectionRecord:
        record_id = section_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            connection.execute(
                """
                INSERT INTO resume_sections(
                    section_id, resume_id, section_type, title, order_index,
                    visible, locked, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record_id,
                    resume_id,
                    section_type.strip(),
                    title.strip(),
                    order_index,
                    int(visible),
                    int(locked),
                    now,
                    now,
                ),
            )
            self._bump_resume(connection, resume_id, now)
        return self.get_resume_section(record_id)

    def get_resume_section(self, section_id: str) -> ResumeSectionRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "resume_sections", "section_id", section_id, "resume_section"
            )
        return self._section_from_row(row)

    def list_resume_sections(self, resume_id: str) -> list[ResumeSectionRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            rows = connection.execute(
                """
                SELECT * FROM resume_sections
                 WHERE resume_id = ?
                 ORDER BY order_index, created_at
                """,
                (resume_id,),
            ).fetchall()
        return [self._section_from_row(row) for row in rows]

    def update_resume_section(
        self,
        section_id: str,
        *,
        expected_revision: int,
        title: str | None = None,
        order_index: int | None = None,
        visible: bool | None = None,
        locked: bool | None = None,
    ) -> ResumeSectionRecord:
        return self.update_resume_section_aggregate(
            section_id,
            expected_revision=expected_revision,
            title=title,
            order_index=order_index,
            visible=visible,
            locked=locked,
        )

    def update_resume_section_aggregate(
        self,
        section_id: str,
        *,
        expected_revision: int,
        title: str | None = None,
        order_index: int | None = None,
        visible: bool | None = None,
        locked: bool | None = None,
        block_ids: Sequence[str] | None = None,
    ) -> ResumeSectionRecord:
        """Atomically update section fields, lock state, and optional block order."""

        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_sections",
                "section_id",
                section_id,
                expected_revision,
                "resume_section",
            )
            if bool(current["locked"]) and locked is not False:
                raise LockedRecordError("resume_section", section_id)
            blocks = connection.execute(
                """
                SELECT * FROM resume_blocks
                 WHERE section_id = ?
                 ORDER BY order_index, created_at
                """,
                (section_id,),
            ).fetchall()
            next_order: list[str] | None = None
            if block_ids is not None:
                next_order = [str(item) for item in block_ids]
                current_by_id = {str(item["block_id"]): item for item in blocks}
                if (
                    len(next_order) != len(current_by_id)
                    or len(set(next_order)) != len(next_order)
                    or set(next_order) != set(current_by_id)
                ):
                    raise ValueError("block_ids must list every section block exactly once")
                for next_index, block_id in enumerate(next_order):
                    block = current_by_id[block_id]
                    if int(block["order_index"]) != next_index and bool(block["locked"]):
                        raise LockedRecordError("resume_block", block_id)

            if next_order is not None:
                current_by_id = {str(item["block_id"]): item for item in blocks}
                for next_index, block_id in enumerate(next_order):
                    block = current_by_id[block_id]
                    if int(block["order_index"]) == next_index:
                        continue
                    connection.execute(
                        """
                        UPDATE resume_blocks
                           SET order_index = ?, revision = revision + 1, updated_at = ?
                         WHERE block_id = ?
                        """,
                        (next_index, now, block_id),
                    )
            connection.execute(
                """
                UPDATE resume_sections
                   SET title = ?, order_index = ?, visible = ?, locked = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE section_id = ? AND revision = ?
                """,
                (
                    current["title"] if title is None else title.strip(),
                    current["order_index"] if order_index is None else order_index,
                    current["visible"] if visible is None else int(visible),
                    current["locked"] if locked is None else int(locked),
                    now,
                    section_id,
                    expected_revision,
                ),
            )
            self._bump_resume(connection, str(current["resume_id"]), now)
        return self.get_resume_section(section_id)

    def set_resume_section_lock(
        self,
        section_id: str,
        locked: bool,
        *,
        expected_revision: int,
    ) -> ResumeSectionRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_sections",
                "section_id",
                section_id,
                expected_revision,
                "resume_section",
            )
            connection.execute(
                """
                UPDATE resume_sections
                   SET locked = ?, revision = revision + 1, updated_at = ?
                 WHERE section_id = ? AND revision = ?
                """,
                (int(locked), now, section_id, expected_revision),
            )
            self._bump_resume(connection, str(current["resume_id"]), now)
        return self.get_resume_section(section_id)

    def delete_resume_section(self, section_id: str, *, expected_revision: int) -> None:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_sections",
                "section_id",
                section_id,
                expected_revision,
                "resume_section",
            )
            if bool(current["locked"]):
                raise LockedRecordError("resume_section", section_id)
            locked_child = connection.execute(
                "SELECT block_id FROM resume_blocks WHERE section_id = ? AND locked = 1 LIMIT 1",
                (section_id,),
            ).fetchone()
            if locked_child is not None:
                raise LockedRecordError("resume_block", str(locked_child["block_id"]))
            connection.execute("DELETE FROM resume_sections WHERE section_id = ?", (section_id,))
            self._bump_resume(connection, str(current["resume_id"]), now)

    def create_resume_block(
        self,
        resume_id: str,
        section_id: str,
        block_type: str,
        content: Mapping[str, Any],
        *,
        parent_block_id: str | None = None,
        order_index: int = 0,
        locked: bool = False,
        source_material_ids: Sequence[str] = (),
        source_fact_ids: Sequence[str] = (),
        source_evidence_ids: Sequence[str] = (),
        block_id: str | None = None,
    ) -> ResumeBlockRecord:
        record_id = block_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            section = self._require_row(
                connection, "resume_sections", "section_id", section_id, "resume_section"
            )
            if section["resume_id"] != resume_id:
                raise ValueError("section does not belong to resume")
            if bool(section["locked"]):
                raise LockedRecordError("resume_section", section_id)
            if parent_block_id is not None:
                parent = self._require_row(
                    connection,
                    "resume_blocks",
                    "block_id",
                    parent_block_id,
                    "resume_block",
                )
                if parent["resume_id"] != resume_id or parent["section_id"] != section_id:
                    raise ValueError("parent block does not belong to resume section")
                if bool(parent["locked"]):
                    raise LockedRecordError("resume_block", parent_block_id)
            self._validate_material_refs(connection, resume_id, source_material_ids)
            connection.execute(
                """
                INSERT INTO resume_blocks(
                    block_id, resume_id, section_id, parent_block_id, block_type,
                    content_json, order_index, locked, source_material_ids_json,
                    source_fact_ids_json, source_evidence_ids_json, revision,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    record_id,
                    resume_id,
                    section_id,
                    parent_block_id,
                    block_type.strip(),
                    _dump_json(dict(content)),
                    order_index,
                    int(locked),
                    _dump_json(list(source_material_ids)),
                    _dump_json(list(source_fact_ids)),
                    _dump_json(list(source_evidence_ids)),
                    now,
                    now,
                ),
            )
            self._bump_resume(connection, resume_id, now)
        return self.get_resume_block(record_id)

    def get_resume_block(self, block_id: str) -> ResumeBlockRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "resume_blocks", "block_id", block_id, "resume_block"
            )
        return self._block_from_row(row)

    def list_resume_blocks(
        self,
        resume_id: str,
        *,
        section_id: str | None = None,
    ) -> list[ResumeBlockRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            if section_id is None:
                rows = connection.execute(
                    """
                    SELECT b.* FROM resume_blocks AS b
                    JOIN resume_sections AS s ON s.section_id = b.section_id
                    WHERE b.resume_id = ?
                    ORDER BY s.order_index, b.order_index, b.created_at
                    """,
                    (resume_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT * FROM resume_blocks
                     WHERE resume_id = ? AND section_id = ?
                     ORDER BY order_index, created_at
                    """,
                    (resume_id, section_id),
                ).fetchall()
        return [self._block_from_row(row) for row in rows]

    def update_resume_block(
        self,
        block_id: str,
        *,
        expected_revision: int,
        content: Mapping[str, Any] | None = None,
        order_index: int | None = None,
        source_material_ids: Sequence[str] | None = None,
        source_fact_ids: Sequence[str] | None = None,
        source_evidence_ids: Sequence[str] | None = None,
    ) -> ResumeBlockRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_blocks",
                "block_id",
                block_id,
                expected_revision,
                "resume_block",
            )
            self._ensure_block_editable(connection, current)
            materials = (
                _load_list(current["source_material_ids_json"])
                if source_material_ids is None
                else list(source_material_ids)
            )
            self._validate_material_refs(connection, str(current["resume_id"]), materials)
            connection.execute(
                """
                UPDATE resume_blocks
                   SET content_json = ?, order_index = ?, source_material_ids_json = ?,
                       source_fact_ids_json = ?, source_evidence_ids_json = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE block_id = ? AND revision = ?
                """,
                (
                    current["content_json"] if content is None else _dump_json(dict(content)),
                    current["order_index"] if order_index is None else order_index,
                    _dump_json(materials),
                    current["source_fact_ids_json"]
                    if source_fact_ids is None
                    else _dump_json(list(source_fact_ids)),
                    current["source_evidence_ids_json"]
                    if source_evidence_ids is None
                    else _dump_json(list(source_evidence_ids)),
                    now,
                    block_id,
                    expected_revision,
                ),
            )
            self._bump_resume(connection, str(current["resume_id"]), now)
        return self.get_resume_block(block_id)

    def set_resume_block_lock(
        self,
        block_id: str,
        locked: bool,
        *,
        expected_revision: int,
    ) -> ResumeBlockRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_blocks",
                "block_id",
                block_id,
                expected_revision,
                "resume_block",
            )
            section = self._require_row(
                connection,
                "resume_sections",
                "section_id",
                str(current["section_id"]),
                "resume_section",
            )
            if bool(section["locked"]):
                raise LockedRecordError("resume_section", str(section["section_id"]))
            connection.execute(
                """
                UPDATE resume_blocks
                   SET locked = ?, revision = revision + 1, updated_at = ?
                 WHERE block_id = ? AND revision = ?
                """,
                (int(locked), now, block_id, expected_revision),
            )
            self._bump_resume(connection, str(current["resume_id"]), now)
        return self.get_resume_block(block_id)

    def delete_resume_block(self, block_id: str, *, expected_revision: int) -> None:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection,
                "resume_blocks",
                "block_id",
                block_id,
                expected_revision,
                "resume_block",
            )
            self._ensure_block_editable(connection, current)
            locked_descendant = connection.execute(
                """
                WITH RECURSIVE descendants(block_id) AS (
                    SELECT block_id FROM resume_blocks WHERE parent_block_id = ?
                    UNION ALL
                    SELECT child.block_id
                      FROM resume_blocks AS child
                      JOIN descendants AS parent ON child.parent_block_id = parent.block_id
                )
                SELECT b.block_id
                  FROM resume_blocks AS b
                  JOIN descendants AS d ON d.block_id = b.block_id
                 WHERE b.locked = 1
                 LIMIT 1
                """,
                (block_id,),
            ).fetchone()
            if locked_descendant is not None:
                raise LockedRecordError("resume_block", str(locked_descendant["block_id"]))
            connection.execute("DELETE FROM resume_blocks WHERE block_id = ?", (block_id,))
            self._bump_resume(connection, str(current["resume_id"]), now)

    # Immutable version snapshots

    def get_resume_snapshot(self, resume_id: str) -> dict[str, Any]:
        with self.database.transaction(immediate=False) as connection:
            return self._snapshot_resume(connection, resume_id)

    def create_resume_version(
        self,
        resume_id: str,
        label: str,
        *,
        note: str = "",
        version_id: str | None = None,
    ) -> ResumeVersionRecord:
        with self.database.transaction() as connection:
            record_id = self._create_version_in_connection(
                connection,
                resume_id,
                label,
                note=note,
                version_id=version_id,
            )
        return self.get_resume_version(record_id)

    def get_resume_version(self, version_id: str) -> ResumeVersionRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "resume_versions", "version_id", version_id, "resume_version"
            )
        return self._version_from_row(row)

    def list_resume_versions(self, resume_id: str) -> list[ResumeVersionRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            rows = connection.execute(
                """
                SELECT * FROM resume_versions
                 WHERE resume_id = ?
                 ORDER BY version_no DESC
                """,
                (resume_id,),
            ).fetchall()
        return [self._version_from_row(row) for row in rows]

    def restore_resume_version(
        self,
        resume_id: str,
        version_id: str,
        *,
        expected_revision: int,
        preserve_current: bool = True,
    ) -> ResumeRecord:
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "resumes", "resume_id", resume_id, expected_revision, "resume"
            )
            version = self._require_row(
                connection, "resume_versions", "version_id", version_id, "resume_version"
            )
            if version["resume_id"] != resume_id:
                raise ValueError("version does not belong to resume")
            if preserve_current:
                self._create_version_in_connection(
                    connection,
                    resume_id,
                    f"恢复前自动备份 r{expected_revision}",
                )
            snapshot = _load_object(version["snapshot_json"])
            resume_snapshot = snapshot.get("resume")
            sections = snapshot.get("sections")
            blocks = snapshot.get("blocks")
            if not isinstance(resume_snapshot, dict) or not isinstance(sections, list) or not isinstance(blocks, list):
                raise ValueError("resume version snapshot is invalid")
            connection.execute("DELETE FROM resume_sections WHERE resume_id = ?", (resume_id,))
            strategy_id = resume_snapshot.get("strategy_id")
            if strategy_id is not None:
                strategy = self._require_row(
                    connection,
                    "resume_strategies",
                    "strategy_id",
                    str(strategy_id),
                    "resume_strategy",
                )
                if strategy["target_job_id"] != current["target_job_id"]:
                    raise ValueError("snapshot strategy does not belong to resume target job")
            connection.execute(
                """
                UPDATE resumes
                   SET strategy_id = ?, title = ?, target_pages = ?, section_order_json = ?,
                       revision = revision + 1, updated_at = ?
                 WHERE resume_id = ? AND revision = ?
                """,
                (
                    strategy_id,
                    str(resume_snapshot.get("title", current["title"])),
                    int(resume_snapshot.get("target_pages", current["target_pages"])),
                    _dump_json(resume_snapshot.get("section_order", [])),
                    now,
                    resume_id,
                    expected_revision,
                ),
            )
            self._restore_snapshot_structure(connection, resume_id, sections, blocks, now)
        return self.get_resume(resume_id)

    # AI task state and generated artifacts

    def create_ai_task(
        self,
        task_type: str,
        resource_type: str,
        *,
        resource_id: str | None = None,
        base_revision: int | None = None,
        metadata: Mapping[str, Any] | None = None,
        task_id: str | None = None,
    ) -> AITaskRecord:
        if base_revision is not None and base_revision < 1:
            raise ValueError("base_revision must be positive")
        record_id = task_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            connection.execute(
                """
                INSERT INTO ai_tasks(
                    task_id, task_type, resource_type, resource_id, base_revision,
                    state, progress, attempt_count, metadata_json, result_resource_id,
                    error_code, revision, created_at, started_at, finished_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', 0, 0, ?, NULL, NULL, 1, ?, NULL, NULL, ?)
                """,
                (
                    record_id,
                    task_type.strip(),
                    resource_type.strip(),
                    resource_id,
                    base_revision,
                    _dump_json(dict(metadata or {})),
                    now,
                    now,
                ),
            )
        return self.get_ai_task(record_id)

    def get_ai_task(self, task_id: str) -> AITaskRecord:
        with self.database.connection() as connection:
            row = self._require_row(connection, "ai_tasks", "task_id", task_id, "ai_task")
        return self._task_from_row(row)

    def list_ai_tasks(
        self,
        *,
        states: Sequence[TaskState | str] | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        limit: int = 100,
    ) -> list[AITaskRecord]:
        if limit < 1:
            raise ValueError("limit must be positive")
        clauses: list[str] = []
        parameters: list[Any] = []
        if states:
            values = [TaskState(state).value for state in states]
            clauses.append("state IN (" + ",".join("?" for _ in values) + ")")
            parameters.extend(values)
        if resource_type is not None:
            clauses.append("resource_type = ?")
            parameters.append(resource_type)
        if resource_id is not None:
            clauses.append("resource_id = ?")
            parameters.append(resource_id)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        parameters.append(limit)
        with self.database.connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM ai_tasks{where} ORDER BY created_at DESC LIMIT ?",  # noqa: S608
                parameters,
            ).fetchall()
        return [self._task_from_row(row) for row in rows]

    def update_ai_task(
        self,
        task_id: str,
        *,
        expected_revision: int,
        state: TaskState | str | None = None,
        progress: int | None = None,
        metadata: Mapping[str, Any] | None = None,
        result_resource_id: str | None | object = _UNSET,
        error_code: str | None | object = _UNSET,
        increment_attempt: bool = False,
    ) -> AITaskRecord:
        if progress is not None and not 0 <= progress <= 100:
            raise ValueError("progress must be between 0 and 100")
        transitions = {
            TaskState.QUEUED: {
                TaskState.RUNNING,
                TaskState.FAILED,
                TaskState.CANCELLED,
                TaskState.STALE,
            },
            TaskState.RUNNING: {
                TaskState.COMPLETED,
                TaskState.FAILED,
                TaskState.CANCELLED,
                TaskState.STALE,
            },
            TaskState.COMPLETED: set(),
            TaskState.FAILED: set(),
            TaskState.CANCELLED: set(),
            TaskState.STALE: set(),
        }
        now = _utc_now()
        with self.database.transaction() as connection:
            current = self._require_revision(
                connection, "ai_tasks", "task_id", task_id, expected_revision, "ai_task"
            )
            source = TaskState(current["state"])
            target = source if state is None else TaskState(state)
            terminal = {
                TaskState.COMPLETED,
                TaskState.FAILED,
                TaskState.CANCELLED,
                TaskState.STALE,
            }
            if source in terminal:
                raise InvalidStateTransitionError(
                    "ai_task", task_id, source.value, target.value
                )
            if target != source and target not in transitions[source]:
                raise InvalidStateTransitionError("ai_task", task_id, source.value, target.value)
            next_progress = int(current["progress"]) if progress is None else progress
            if next_progress < int(current["progress"]):
                raise ValueError("task progress must not move backwards")
            if target == TaskState.COMPLETED:
                next_progress = 100
            started_at = current["started_at"]
            if target == TaskState.RUNNING and started_at is None:
                started_at = now
            finished_at = now if target in terminal else current["finished_at"]
            attempts = int(current["attempt_count"])
            if increment_attempt or (source == TaskState.QUEUED and target == TaskState.RUNNING):
                attempts += 1
            connection.execute(
                """
                UPDATE ai_tasks
                   SET state = ?, progress = ?, attempt_count = ?, metadata_json = ?,
                       result_resource_id = ?, error_code = ?, revision = revision + 1,
                       started_at = ?, finished_at = ?, updated_at = ?
                 WHERE task_id = ? AND revision = ?
                """,
                (
                    target.value,
                    next_progress,
                    attempts,
                    current["metadata_json"]
                    if metadata is None
                    else _dump_json(dict(metadata)),
                    current["result_resource_id"]
                    if result_resource_id is _UNSET
                    else result_resource_id,
                    current["error_code"] if error_code is _UNSET else error_code,
                    started_at,
                    finished_at,
                    now,
                    task_id,
                    expected_revision,
                ),
            )
        return self.get_ai_task(task_id)

    def mark_interrupted_ai_tasks(self, *, error_code: str = "SERVICE_RESTARTED") -> int:
        now = _utc_now()
        with self.database.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                   SET state = 'failed', error_code = ?, finished_at = ?, updated_at = ?,
                       revision = revision + 1
                 WHERE state IN ('queued', 'running')
                """,
                (error_code, now, now),
            )
            return int(cursor.rowcount)

    def create_ai_artifact(
        self,
        resume_id: str,
        kind: ArtifactKind | str,
        path: str | Path,
        *,
        version_id: str | None = None,
        page_count: int | None = None,
        checksum_sha256: str | None = None,
        artifact_id: str | None = None,
    ) -> AIArtifactRecord:
        if page_count is not None and page_count < 1:
            raise ValueError("page_count must be positive")
        record_id = artifact_id or _new_id()
        now = _utc_now()
        with self.database.transaction() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            if version_id is not None:
                version = self._require_row(
                    connection,
                    "resume_versions",
                    "version_id",
                    version_id,
                    "resume_version",
                )
                if version["resume_id"] != resume_id:
                    raise ValueError("version does not belong to resume")
            connection.execute(
                """
                INSERT INTO ai_artifacts(
                    artifact_id, resume_id, version_id, kind, path,
                    page_count, checksum_sha256, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    resume_id,
                    version_id,
                    ArtifactKind(kind).value,
                    str(Path(path)),
                    page_count,
                    checksum_sha256,
                    now,
                ),
            )
        return self.get_ai_artifact(record_id)

    def get_ai_artifact(self, artifact_id: str) -> AIArtifactRecord:
        with self.database.connection() as connection:
            row = self._require_row(
                connection, "ai_artifacts", "artifact_id", artifact_id, "ai_artifact"
            )
        return self._artifact_from_row(row)

    def list_ai_artifacts(self, resume_id: str) -> list[AIArtifactRecord]:
        with self.database.connection() as connection:
            self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
            rows = connection.execute(
                """
                SELECT * FROM ai_artifacts
                 WHERE resume_id = ?
                 ORDER BY created_at DESC
                """,
                (resume_id,),
            ).fetchall()
        return [self._artifact_from_row(row) for row in rows]

    def delete_ai_artifact(self, artifact_id: str) -> None:
        with self.database.transaction() as connection:
            self._require_row(
                connection, "ai_artifacts", "artifact_id", artifact_id, "ai_artifact"
            )
            connection.execute("DELETE FROM ai_artifacts WHERE artifact_id = ?", (artifact_id,))

    # Internal aggregate helpers

    @staticmethod
    def _bump_profile(connection: sqlite3.Connection, profile_id: str, now: str) -> None:
        cursor = connection.execute(
            "UPDATE profiles SET revision = revision + 1, updated_at = ? WHERE profile_id = ?",
            (now, profile_id),
        )
        if cursor.rowcount != 1:
            raise RecordNotFoundError("profile", profile_id)

    @staticmethod
    def _mark_profile_dependents_stale(
        connection: sqlite3.Connection,
        profile_id: str,
        now: str,
    ) -> None:
        connection.execute(
            """
            UPDATE resume_strategies
               SET state = 'stale', revision = revision + 1, updated_at = ?
             WHERE state != 'stale'
               AND target_job_id IN (
                   SELECT target_job_id FROM target_jobs WHERE profile_id = ?
               )
            """,
            (now, profile_id),
        )
        connection.execute(
            """
            UPDATE job_analyses
               SET stale = 1
             WHERE stale = 0
               AND target_job_id IN (
                   SELECT target_job_id FROM target_jobs WHERE profile_id = ?
               )
            """,
            (profile_id,),
        )

    @staticmethod
    def _bump_resume(connection: sqlite3.Connection, resume_id: str, now: str) -> None:
        cursor = connection.execute(
            "UPDATE resumes SET revision = revision + 1, updated_at = ? WHERE resume_id = ?",
            (now, resume_id),
        )
        if cursor.rowcount != 1:
            raise RecordNotFoundError("resume", resume_id)

    @classmethod
    def _ensure_block_editable(cls, connection: sqlite3.Connection, block: sqlite3.Row) -> None:
        if bool(block["locked"]):
            raise LockedRecordError("resume_block", str(block["block_id"]))
        section = cls._require_row(
            connection,
            "resume_sections",
            "section_id",
            str(block["section_id"]),
            "resume_section",
        )
        if bool(section["locked"]):
            raise LockedRecordError("resume_section", str(section["section_id"]))

    @classmethod
    def _validate_material_refs(
        cls,
        connection: sqlite3.Connection,
        resume_id: str,
        material_ids: Sequence[str],
    ) -> None:
        resume = cls._require_row(connection, "resumes", "resume_id", resume_id, "resume")
        for material_id in dict.fromkeys(material_ids):
            material = cls._require_row(
                connection, "materials", "material_id", material_id, "material"
            )
            if material["profile_id"] != resume["profile_id"]:
                raise ValueError("source material does not belong to resume profile")

    def _create_version_in_connection(
        self,
        connection: sqlite3.Connection,
        resume_id: str,
        label: str,
        *,
        note: str = "",
        version_id: str | None = None,
    ) -> str:
        self._require_row(connection, "resumes", "resume_id", resume_id, "resume")
        row = connection.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 AS next_no FROM resume_versions WHERE resume_id = ?",
            (resume_id,),
        ).fetchone()
        version_no = int(row["next_no"])
        record_id = version_id or _new_id()
        snapshot = self._snapshot_resume(connection, resume_id)
        snapshot["note"] = note.strip()
        connection.execute(
            """
            INSERT INTO resume_versions(
                version_id, resume_id, version_no, label, snapshot_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                record_id,
                resume_id,
                version_no,
                label.strip() or f"v{version_no}",
                _dump_json(snapshot),
                _utc_now(),
            ),
        )
        return record_id

    @classmethod
    def _snapshot_resume(
        cls,
        connection: sqlite3.Connection,
        resume_id: str,
    ) -> dict[str, Any]:
        resume = cls._require_row(connection, "resumes", "resume_id", resume_id, "resume")
        sections = connection.execute(
            "SELECT * FROM resume_sections WHERE resume_id = ? ORDER BY order_index, created_at",
            (resume_id,),
        ).fetchall()
        blocks = connection.execute(
            """
            SELECT b.* FROM resume_blocks AS b
            JOIN resume_sections AS s ON s.section_id = b.section_id
            WHERE b.resume_id = ?
            ORDER BY s.order_index, b.order_index, b.created_at
            """,
            (resume_id,),
        ).fetchall()
        return {
            "schema_version": 1,
            "resume": {
                "strategy_id": resume["strategy_id"],
                "title": resume["title"],
                "target_pages": int(resume["target_pages"]),
                "section_order": _load_list(resume["section_order_json"]),
            },
            "sections": [
                {
                    "section_id": row["section_id"],
                    "section_type": row["section_type"],
                    "title": row["title"],
                    "order_index": int(row["order_index"]),
                    "visible": bool(row["visible"]),
                    "locked": bool(row["locked"]),
                }
                for row in sections
            ],
            "blocks": [
                {
                    "block_id": row["block_id"],
                    "section_id": row["section_id"],
                    "parent_block_id": row["parent_block_id"],
                    "block_type": row["block_type"],
                    "content": _load_object(row["content_json"]),
                    "order_index": int(row["order_index"]),
                    "locked": bool(row["locked"]),
                    "source_material_ids": _load_list(row["source_material_ids_json"]),
                    "source_fact_ids": _load_list(row["source_fact_ids_json"]),
                    "source_evidence_ids": _load_list(row["source_evidence_ids_json"]),
                }
                for row in blocks
            ],
        }

    @classmethod
    def _restore_snapshot_structure(
        cls,
        connection: sqlite3.Connection,
        resume_id: str,
        sections: list[Any],
        blocks: list[Any],
        now: str,
    ) -> None:
        section_map: dict[str, str] = {}
        for raw in sections:
            if not isinstance(raw, dict) or not isinstance(raw.get("section_id"), str):
                raise ValueError("resume version section is invalid")
            old_id = raw["section_id"]
            new_id = _new_id()
            section_map[old_id] = new_id
            connection.execute(
                """
                INSERT INTO resume_sections(
                    section_id, resume_id, section_type, title, order_index,
                    visible, locked, revision, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    new_id,
                    resume_id,
                    str(raw.get("section_type", "other")),
                    str(raw.get("title", "")),
                    int(raw.get("order_index", 0)),
                    int(bool(raw.get("visible", True))),
                    int(bool(raw.get("locked", False))),
                    now,
                    now,
                ),
            )

        pending = [raw for raw in blocks]
        block_map: dict[str, str] = {}
        while pending:
            remaining: list[Any] = []
            progressed = False
            for raw in pending:
                if not isinstance(raw, dict) or not isinstance(raw.get("block_id"), str):
                    raise ValueError("resume version block is invalid")
                old_parent = raw.get("parent_block_id")
                if old_parent is not None and old_parent not in block_map:
                    remaining.append(raw)
                    continue
                old_section = raw.get("section_id")
                if old_section not in section_map:
                    raise ValueError("resume version block references an unknown section")
                new_id = _new_id()
                block_map[raw["block_id"]] = new_id
                content = raw.get("content", {})
                if not isinstance(content, dict):
                    raise ValueError("resume version block content is invalid")
                connection.execute(
                    """
                    INSERT INTO resume_blocks(
                        block_id, resume_id, section_id, parent_block_id, block_type,
                        content_json, order_index, locked, source_material_ids_json,
                        source_fact_ids_json, source_evidence_ids_json, revision,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        new_id,
                        resume_id,
                        section_map[str(old_section)],
                        block_map.get(str(old_parent)) if old_parent is not None else None,
                        str(raw.get("block_type", "text")),
                        _dump_json(content),
                        int(raw.get("order_index", 0)),
                        int(bool(raw.get("locked", False))),
                        _dump_json(raw.get("source_material_ids", [])),
                        _dump_json(raw.get("source_fact_ids", [])),
                        _dump_json(raw.get("source_evidence_ids", [])),
                        now,
                        now,
                    ),
                )
                progressed = True
            if not progressed:
                raise ValueError("resume version block hierarchy is cyclic or incomplete")
            pending = remaining

    # Row conversion

    @staticmethod
    def _profile_from_row(row: sqlite3.Row) -> CandidateProfileRecord:
        return CandidateProfileRecord(
            profile_id=row["profile_id"],
            basic_info=_load_object(row["basic_info_json"]),
            raw_source_text=row["raw_source_text"],
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _material_from_row(row: sqlite3.Row) -> MaterialRecord:
        return MaterialRecord(
            material_id=row["material_id"],
            profile_id=row["profile_id"],
            material_type=row["material_type"],
            title=row["title"],
            payload=_load_object(row["payload_json"]),
            enabled=bool(row["enabled"]),
            order_index=row["order_index"],
            revision=row["revision"],
            archived_at=row["archived_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _target_job_from_row(row: sqlite3.Row) -> TargetJobRecord:
        return TargetJobRecord(
            target_job_id=row["target_job_id"],
            profile_id=row["profile_id"],
            company=row["company"],
            role=row["role"],
            jd_text=row["jd_text"],
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _analysis_from_row(row: sqlite3.Row) -> JobAnalysisRecord:
        return JobAnalysisRecord(
            analysis_id=row["analysis_id"],
            target_job_id=row["target_job_id"],
            profile_revision=row["profile_revision"],
            target_job_revision=row["target_job_revision"],
            payload=_load_object(row["payload_json"]),
            stale=bool(row["stale"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _strategy_from_row(row: sqlite3.Row) -> ResumeStrategyRecord:
        return ResumeStrategyRecord(
            strategy_id=row["strategy_id"],
            target_job_id=row["target_job_id"],
            analysis_id=row["analysis_id"],
            state=row["state"],
            payload=_load_object(row["payload_json"]),
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _resume_from_row(row: sqlite3.Row) -> ResumeRecord:
        return ResumeRecord(
            resume_id=row["resume_id"],
            profile_id=row["profile_id"],
            target_job_id=row["target_job_id"],
            strategy_id=row["strategy_id"],
            title=row["title"],
            target_pages=row["target_pages"],
            section_order=_load_list(row["section_order_json"]),
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _section_from_row(row: sqlite3.Row) -> ResumeSectionRecord:
        return ResumeSectionRecord(
            section_id=row["section_id"],
            resume_id=row["resume_id"],
            section_type=row["section_type"],
            title=row["title"],
            order_index=row["order_index"],
            visible=bool(row["visible"]),
            locked=bool(row["locked"]),
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _block_from_row(row: sqlite3.Row) -> ResumeBlockRecord:
        return ResumeBlockRecord(
            block_id=row["block_id"],
            resume_id=row["resume_id"],
            section_id=row["section_id"],
            parent_block_id=row["parent_block_id"],
            block_type=row["block_type"],
            content=_load_object(row["content_json"]),
            order_index=row["order_index"],
            locked=bool(row["locked"]),
            source_material_ids=_load_list(row["source_material_ids_json"]),
            source_fact_ids=_load_list(row["source_fact_ids_json"]),
            source_evidence_ids=_load_list(row["source_evidence_ids_json"]),
            revision=row["revision"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _version_from_row(row: sqlite3.Row) -> ResumeVersionRecord:
        return ResumeVersionRecord(
            version_id=row["version_id"],
            resume_id=row["resume_id"],
            version_no=row["version_no"],
            label=row["label"],
            snapshot=_load_object(row["snapshot_json"]),
            created_at=row["created_at"],
        )

    @staticmethod
    def _task_from_row(row: sqlite3.Row) -> AITaskRecord:
        return AITaskRecord(
            task_id=row["task_id"],
            task_type=row["task_type"],
            resource_type=row["resource_type"],
            resource_id=row["resource_id"],
            base_revision=row["base_revision"],
            state=row["state"],
            progress=row["progress"],
            attempt_count=row["attempt_count"],
            metadata=_load_object(row["metadata_json"]),
            result_resource_id=row["result_resource_id"],
            error_code=row["error_code"],
            revision=row["revision"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _artifact_from_row(row: sqlite3.Row) -> AIArtifactRecord:
        return AIArtifactRecord(
            artifact_id=row["artifact_id"],
            resume_id=row["resume_id"],
            version_id=row["version_id"],
            kind=row["kind"],
            path=row["path"],
            page_count=row["page_count"],
            checksum_sha256=row["checksum_sha256"],
            created_at=row["created_at"],
        )


__all__ = ["WorkbenchStore"]
