from __future__ import annotations

import sqlite3

from app.db.connection import SQLiteDatabase
from app.db.errors import SchemaVersionError


SCHEMA_VERSION = 2


V1_STATEMENTS = (
    """
    CREATE TABLE profiles (
        profile_id TEXT PRIMARY KEY,
        basic_info_json TEXT NOT NULL,
        raw_source_text TEXT,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE materials (
        material_id TEXT PRIMARY KEY,
        profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        material_type TEXT NOT NULL,
        title TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        order_index INTEGER NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        archived_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_materials_profile_order ON materials(profile_id, archived_at, order_index, created_at)",
    """
    CREATE TABLE target_jobs (
        target_job_id TEXT PRIMARY KEY,
        profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        company TEXT,
        role TEXT,
        jd_text TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_target_jobs_profile_created ON target_jobs(profile_id, created_at DESC)",
    """
    CREATE TABLE job_analyses (
        analysis_id TEXT PRIMARY KEY,
        target_job_id TEXT NOT NULL REFERENCES target_jobs(target_job_id) ON DELETE CASCADE,
        profile_revision INTEGER NOT NULL CHECK (profile_revision >= 1),
        target_job_revision INTEGER NOT NULL CHECK (target_job_revision >= 1),
        payload_json TEXT NOT NULL,
        stale INTEGER NOT NULL CHECK (stale IN (0, 1)),
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_job_analyses_job_created ON job_analyses(target_job_id, created_at DESC)",
    """
    CREATE TABLE resume_strategies (
        strategy_id TEXT PRIMARY KEY,
        target_job_id TEXT NOT NULL REFERENCES target_jobs(target_job_id) ON DELETE CASCADE,
        analysis_id TEXT NOT NULL REFERENCES job_analyses(analysis_id) ON DELETE CASCADE,
        state TEXT NOT NULL CHECK (state IN ('draft', 'confirmed', 'stale')),
        payload_json TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_strategies_job_created ON resume_strategies(target_job_id, created_at DESC)",
    """
    CREATE TABLE resumes (
        resume_id TEXT PRIMARY KEY,
        profile_id TEXT NOT NULL REFERENCES profiles(profile_id) ON DELETE CASCADE,
        target_job_id TEXT NOT NULL REFERENCES target_jobs(target_job_id) ON DELETE CASCADE,
        strategy_id TEXT REFERENCES resume_strategies(strategy_id) ON DELETE SET NULL,
        title TEXT NOT NULL,
        target_pages INTEGER NOT NULL CHECK (target_pages BETWEEN 1 AND 3),
        section_order_json TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_resumes_job_updated ON resumes(target_job_id, updated_at DESC)",
    """
    CREATE TABLE resume_sections (
        section_id TEXT PRIMARY KEY,
        resume_id TEXT NOT NULL REFERENCES resumes(resume_id) ON DELETE CASCADE,
        section_type TEXT NOT NULL,
        title TEXT NOT NULL,
        order_index INTEGER NOT NULL,
        visible INTEGER NOT NULL CHECK (visible IN (0, 1)),
        locked INTEGER NOT NULL CHECK (locked IN (0, 1)),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_sections_resume_order ON resume_sections(resume_id, order_index, created_at)",
    """
    CREATE TABLE resume_blocks (
        block_id TEXT PRIMARY KEY,
        resume_id TEXT NOT NULL REFERENCES resumes(resume_id) ON DELETE CASCADE,
        section_id TEXT NOT NULL REFERENCES resume_sections(section_id) ON DELETE CASCADE,
        parent_block_id TEXT REFERENCES resume_blocks(block_id) ON DELETE CASCADE,
        block_type TEXT NOT NULL,
        content_json TEXT NOT NULL,
        order_index INTEGER NOT NULL,
        locked INTEGER NOT NULL CHECK (locked IN (0, 1)),
        source_material_ids_json TEXT NOT NULL,
        source_fact_ids_json TEXT NOT NULL,
        source_evidence_ids_json TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_blocks_section_order ON resume_blocks(section_id, order_index, created_at)",
    "CREATE INDEX idx_blocks_resume ON resume_blocks(resume_id)",
    """
    CREATE TABLE resume_versions (
        version_id TEXT PRIMARY KEY,
        resume_id TEXT NOT NULL REFERENCES resumes(resume_id) ON DELETE CASCADE,
        version_no INTEGER NOT NULL CHECK (version_no >= 1),
        label TEXT NOT NULL,
        snapshot_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (resume_id, version_no)
    )
    """,
    "CREATE INDEX idx_versions_resume_no ON resume_versions(resume_id, version_no DESC)",
    """
    CREATE TABLE ai_tasks (
        task_id TEXT PRIMARY KEY,
        task_type TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        resource_id TEXT,
        base_revision INTEGER CHECK (base_revision IS NULL OR base_revision >= 1),
        state TEXT NOT NULL CHECK (state IN ('queued', 'running', 'completed', 'failed', 'cancelled', 'stale')),
        progress INTEGER NOT NULL CHECK (progress BETWEEN 0 AND 100),
        attempt_count INTEGER NOT NULL CHECK (attempt_count >= 0),
        metadata_json TEXT NOT NULL,
        result_resource_id TEXT,
        error_code TEXT,
        revision INTEGER NOT NULL CHECK (revision >= 1),
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_ai_tasks_state_created ON ai_tasks(state, created_at)",
    "CREATE INDEX idx_ai_tasks_resource ON ai_tasks(resource_type, resource_id, created_at DESC)",
    """
    CREATE TABLE ai_artifacts (
        artifact_id TEXT PRIMARY KEY,
        resume_id TEXT NOT NULL REFERENCES resumes(resume_id) ON DELETE CASCADE,
        version_id TEXT REFERENCES resume_versions(version_id) ON DELETE SET NULL,
        kind TEXT NOT NULL CHECK (kind IN ('docx', 'pdf', 'preview')),
        path TEXT NOT NULL UNIQUE,
        page_count INTEGER CHECK (page_count IS NULL OR page_count >= 1),
        checksum_sha256 TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX idx_artifacts_resume_created ON ai_artifacts(resume_id, created_at DESC)",
)


V2_STATEMENTS = (
    """
    CREATE TABLE workspace_settings (
        settings_id INTEGER PRIMARY KEY CHECK (settings_id = 1),
        output_dir TEXT NOT NULL CHECK (length(trim(output_dir)) > 0),
        target_pages INTEGER NOT NULL CHECK (target_pages BETWEEN 1 AND 3),
        preview_scale REAL NOT NULL CHECK (preview_scale BETWEEN 0.45 AND 0.82),
        updated_at TEXT NOT NULL
    )
    """,
)


MIGRATIONS = {
    1: V1_STATEMENTS,
    2: V2_STATEMENTS,
}


def initialize_schema(database: SQLiteDatabase) -> None:
    with database.transaction() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        row = connection.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()
        current = int(row["version"])
        if current > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"database schema {current} is newer than supported version {SCHEMA_VERSION}"
            )
        for version in range(current + 1, SCHEMA_VERSION + 1):
            statements = MIGRATIONS.get(version)
            if statements is None:
                raise SchemaVersionError(f"no migration path from schema {current}")
            for statement in statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations(version, applied_at) VALUES (?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))",
                (version,),
            )
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def read_schema_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()
    return int(row["version"])


__all__ = ["SCHEMA_VERSION", "initialize_schema", "read_schema_version"]
