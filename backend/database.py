"""SQLite database initialization and data access helpers for HireGenius AI."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

_data_dir = (os.getenv("DATA_DIR") or "").strip()
_default_db = str(Path(_data_dir) / "hiregenius.db") if _data_dir else "./hiregenius.db"
_raw_db_path = (os.getenv("DATABASE_PATH") or _default_db).strip()
DB_PATH = Path(_raw_db_path)
if not DB_PATH.is_absolute():
    DB_PATH = (BASE_DIR / DB_PATH).resolve()


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row_factory and foreign keys enabled."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create all required SQLite tables and indexes if they do not exist."""
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS screening_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_description_id INTEGER,
                batch_name TEXT NOT NULL,
                total_files INTEGER NOT NULL DEFAULT 0,
                analysed_count INTEGER NOT NULL DEFAULT 0,
                average_score REAL NOT NULL DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'Uploaded',
                created_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY (job_description_id) REFERENCES job_descriptions(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS job_descriptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                company_name TEXT NOT NULL DEFAULT '',
                required_skills_json TEXT NOT NULL DEFAULT '[]',
                experience_level TEXT NOT NULL DEFAULT '',
                salary_range TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                job_type TEXT NOT NULL DEFAULT '',
                overview TEXT NOT NULL DEFAULT '',
                responsibilities_json TEXT NOT NULL DEFAULT '[]',
                required_qualifications_json TEXT NOT NULL DEFAULT '[]',
                preferred_skills_json TEXT NOT NULL DEFAULT '[]',
                benefits_json TEXT NOT NULL DEFAULT '[]',
                application_instructions TEXT NOT NULL DEFAULT '',
                full_text TEXT NOT NULL,
                parsed_requirements_json TEXT NOT NULL DEFAULT '{}',
                platform_recommendations_json TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT 'uploaded',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER,
                full_name TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                masked_text TEXT NOT NULL,
                skills_json TEXT NOT NULL DEFAULT '[]',
                education_json TEXT NOT NULL DEFAULT '[]',
                experience_json TEXT NOT NULL DEFAULT '[]',
                projects_json TEXT NOT NULL DEFAULT '[]',
                certifications_json TEXT NOT NULL DEFAULT '[]',
                experience_years REAL NOT NULL DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'Pending Analysis',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (batch_id) REFERENCES screening_batches(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS screening_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER,
                candidate_id INTEGER NOT NULL,
                job_description_id INTEGER NOT NULL,
                matching_score REAL NOT NULL,
                score_breakdown_json TEXT NOT NULL DEFAULT '{}',
                relevant_skills_json TEXT NOT NULL DEFAULT '[]',
                matched_requirements_json TEXT NOT NULL DEFAULT '[]',
                missing_requirements_json TEXT NOT NULL DEFAULT '[]',
                strengths_json TEXT NOT NULL DEFAULT '[]',
                areas_for_evaluation_json TEXT NOT NULL DEFAULT '[]',
                ai_explanation TEXT NOT NULL,
                interview_questions_json TEXT NOT NULL DEFAULT '[]',
                needs_manual_review INTEGER NOT NULL DEFAULT 0,
                review_reason TEXT NOT NULL DEFAULT '',
                model_used TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (batch_id) REFERENCES screening_batches(id) ON DELETE CASCADE,
                FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
                FOREIGN KEY (job_description_id) REFERENCES job_descriptions(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS recruiter_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                candidate_id INTEGER NOT NULL,
                author TEXT NOT NULL DEFAULT 'Recruiter',
                note TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_candidates_status ON candidates(status);
            CREATE INDEX IF NOT EXISTS idx_candidates_batch ON candidates(batch_id);
            CREATE INDEX IF NOT EXISTS idx_screening_candidate ON screening_results(candidate_id);
            CREATE INDEX IF NOT EXISTS idx_screening_score ON screening_results(matching_score DESC);
            CREATE INDEX IF NOT EXISTS idx_notes_candidate ON recruiter_notes(candidate_id);
            """
        )


def json_loads_safe(raw: str | None, default: Any) -> Any:
    """Safely parse a JSON column string, returning default on invalid input."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def format_candidate_code(candidate_id: int) -> str:
    """Format an integer candidate ID as a readable identifier."""
    return f"HG-{candidate_id:04d}"


def serialize_candidate_row(
    row: sqlite3.Row,
    screening_row: sqlite3.Row | None = None,
    notes_rows: list[sqlite3.Row] | None = None,
) -> dict[str, Any]:
    """Convert candidate + optional latest screening result + notes into an API dictionary."""
    candidate_id = int(row["id"])
    data: dict[str, Any] = {
        "id": candidate_id,
        "candidate_id": candidate_id,
        "candidate_code": format_candidate_code(candidate_id),
        "batch_id": row["batch_id"],
        "name": row["full_name"],
        "original_filename": row["original_filename"],
        "file_type": row["file_type"],
        "file_size_bytes": row["file_size_bytes"],
        "skills": json_loads_safe(row["skills_json"], []),
        "education": json_loads_safe(row["education_json"], []),
        "experience": json_loads_safe(row["experience_json"], []),
        "projects": json_loads_safe(row["projects_json"], []),
        "certifications": json_loads_safe(row["certifications_json"], []),
        "experience_years": float(row["experience_years"] or 0.0),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "matching_score": None,
        "score_breakdown": {},
        "relevant_skills": [],
        "matched_requirements": [],
        "missing_requirements": [],
        "strengths": [],
        "areas_for_evaluation": [],
        "ai_explanation": "",
        "interview_questions": [],
        "needs_manual_review": False,
        "review_reason": "",
        "job_title": None,
        "job_description_id": None,
        "model_used": None,
        "analysed_at": None,
    }

    if screening_row is not None:
        keys = screening_row.keys()
        data.update(
            {
                "matching_score": round(float(screening_row["matching_score"]), 1),
                "score_breakdown": json_loads_safe(screening_row["score_breakdown_json"], {}),
                "relevant_skills": json_loads_safe(screening_row["relevant_skills_json"], []),
                "matched_requirements": json_loads_safe(screening_row["matched_requirements_json"], []),
                "missing_requirements": json_loads_safe(screening_row["missing_requirements_json"], []),
                "strengths": json_loads_safe(screening_row["strengths_json"], []),
                "areas_for_evaluation": json_loads_safe(screening_row["areas_for_evaluation_json"], []),
                "ai_explanation": screening_row["ai_explanation"],
                "interview_questions": json_loads_safe(screening_row["interview_questions_json"], []),
                "needs_manual_review": bool(screening_row["needs_manual_review"]),
                "review_reason": screening_row["review_reason"] or "",
                "job_description_id": screening_row["job_description_id"],
                "job_title": screening_row["job_title"] if "job_title" in keys else None,
                "model_used": screening_row["model_used"],
                "analysed_at": screening_row["created_at"],
            }
        )

    if notes_rows is not None:
        data["notes"] = [
            {
                "id": int(n["id"]),
                "candidate_id": int(n["candidate_id"]),
                "author": n["author"],
                "note": n["note"],
                "created_at": n["created_at"],
            }
            for n in notes_rows
        ]

    return data
