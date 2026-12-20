"""FastAPI backend entrypoint for HireGenius AI – Intelligent HR Recruitment Agent."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# Ensure sibling backend modules import cleanly regardless of launch directory
_BACKEND_DIR = Path(__file__).resolve().parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ai_client import (
    GeminiServiceError,
    _load_env,
    get_gemini_model,
    sanitize_error_text,
    verify_gemini_connection,
)
from candidate_matcher import evaluate_candidate_against_jd
from database import (
    format_candidate_code,
    get_connection,
    init_db,
    json_loads_safe,
    serialize_candidate_row,
    utc_now_iso,
)
from jd_analyzer import ParsedJobRequirements, analyze_job_description, extract_jd_text_from_file
from job_generator import JobGenerationInput, format_jd_as_text, generate_job_description
from platform_recommender import recommend_platforms_for_jd
from resume_parser import (
    ResumeValidationError,
    delete_stored_resume,
    validate_and_extract_resume,
)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
_load_env()

_data_dir = (os.getenv("DATA_DIR") or "").strip()
_default_upload_dir = str(Path(_data_dir) / "uploads") if _data_dir else "./uploads"
_raw_upload_dir = (os.getenv("UPLOAD_DIR") or _default_upload_dir).strip()
UPLOAD_DIR = Path(_raw_upload_dir)
if not UPLOAD_DIR.is_absolute():
    UPLOAD_DIR = (BASE_DIR / UPLOAD_DIR).resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

IS_RENDER = (os.getenv("RENDER") or "").strip().lower() == "true"
HAS_PERSISTENT_DATA_DIR = bool(_data_dir) or (
    str(UPLOAD_DIR).startswith("/var/data") and str(os.getenv("DATABASE_PATH", "")).startswith("/var/data")
)
if IS_RENDER and not HAS_PERSISTENT_DATA_DIR:
    STORAGE_MODE = "ephemeral"
    STORAGE_WARNING = (
        "Running on Render without a mounted Persistent Disk (DATA_DIR). "
        "SQLite records and uploaded resumes reset on redeploy or free-tier sleep; "
        "mount a paid Render Persistent Disk (e.g., DATA_DIR=/var/data) for durable storage."
    )
elif HAS_PERSISTENT_DATA_DIR:
    STORAGE_MODE = "persistent"
    STORAGE_WARNING = None
else:
    STORAGE_MODE = "local"
    STORAGE_WARNING = None

MAX_UPLOAD_SIZE_MB = float(os.getenv("MAX_UPLOAD_SIZE_MB", "10"))
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_SIZE_MB * 1024 * 1024)
MAX_BATCH_FILES = int(os.getenv("MAX_BATCH_FILES", "25"))

ALLOWED_CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5500,http://localhost:5500",
    ).split(",")
    if origin.strip()
]
_render_external_url = (os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
if _render_external_url and _render_external_url not in ALLOWED_CORS_ORIGINS:
    ALLOWED_CORS_ORIGINS.append(_render_external_url)

VALID_CANDIDATE_STATUSES = {
    "Pending Analysis",
    "Analysed",
    "Shortlisted",
    "Rejected",
    "Manual Review",
}

init_db()

app = FastAPI(
    title="HireGenius AI API",
    description="Enterprise AI-powered HR recruitment, resume screening, JD generation, and candidate management platform.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials="*" not in ALLOWED_CORS_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(GeminiServiceError)
async def gemini_error_handler(_: Request, exc: GeminiServiceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------


class StatusUpdateRequest(BaseModel):
    status: str = Field(..., min_length=2, max_length=40)
    note: str | None = Field(default=None, max_length=2000)


class RecruiterNoteRequest(BaseModel):
    note: str = Field(..., min_length=1, max_length=2000)
    author: str = Field(default="Recruiter", min_length=1, max_length=80)


class JobUpdateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=180)
    full_text: str = Field(..., min_length=20, max_length=30000)


class PlatformRecommendRequest(BaseModel):
    job_description_id: int | None = None
    jd_text: str | None = Field(default=None, max_length=20000)


# ---------------------------------------------------------------------------
# Health & Dashboard Endpoints
# ---------------------------------------------------------------------------


@app.api_route("/api/health", methods=["GET", "HEAD"])
def health_check(refresh: bool = Query(default=False)) -> dict[str, Any]:
    """Verify backend, SQLite database, upload storage, and live Gemini API connectivity without exposing secrets."""
    db_ok = False
    candidate_count = 0
    try:
        with get_connection() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM candidates").fetchone()
            candidate_count = int(row["cnt"])
            db_ok = True
    except Exception:
        db_ok = False

    ai_status = verify_gemini_connection(force_refresh=refresh)

    return {
        "status": "healthy" if db_ok else "degraded",
        "service": "HireGenius AI",
        "database_connected": db_ok,
        "uploads_dir_ready": UPLOAD_DIR.is_dir(),
        "storage_mode": STORAGE_MODE,
        "storage_warning": STORAGE_WARNING,
        "ai_key_present": ai_status["ai_key_present"],
        "ai_connected": ai_status["ai_connected"],
        "ai_configured": ai_status["ai_configured"],
        "ai_status_label": ai_status["ai_status_label"],
        "ai_error": ai_status["ai_error"],
        "env_file_detected": ai_status["env_file_detected"],
        "gemini_model": ai_status["gemini_model"],
        "candidates_count": candidate_count,
        "max_upload_size_mb": MAX_UPLOAD_SIZE_MB,
        "max_batch_files": MAX_BATCH_FILES,
    }


@app.get("/api/dashboard/stats")
def get_dashboard_stats() -> dict[str, Any]:
    """Return real-time recruitment analytics aggregated from SQLite."""
    with get_connection() as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_uploaded,
                SUM(CASE WHEN status = 'Shortlisted' THEN 1 ELSE 0 END) AS shortlisted,
                SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected,
                SUM(CASE WHEN status = 'Manual Review' THEN 1 ELSE 0 END) AS manual_review_status
            FROM candidates
            """
        ).fetchone()

        latest_scores = conn.execute(
            """
            SELECT
                sr.candidate_id,
                sr.matching_score,
                sr.needs_manual_review,
                sr.created_at,
                c.full_name,
                c.status,
                c.skills_json,
                jd.title AS job_title
            FROM screening_results sr
            INNER JOIN (
                SELECT candidate_id, MAX(id) AS max_id
                FROM screening_results
                GROUP BY candidate_id
            ) latest ON sr.id = latest.max_id
            INNER JOIN candidates c ON c.id = sr.candidate_id
            LEFT JOIN job_descriptions jd ON jd.id = sr.job_description_id
            ORDER BY sr.matching_score DESC, sr.id DESC
            """
        ).fetchall()

        total_analysed = len(latest_scores)
        avg_score = (
            round(sum(float(r["matching_score"]) for r in latest_scores) / total_analysed, 1)
            if total_analysed > 0
            else 0.0
        )

        # Count candidates needing manual review (either flagged by AI or explicitly set to Manual Review)
        manual_review_ids = {
            int(r["candidate_id"]) for r in latest_scores if bool(r["needs_manual_review"]) or r["status"] == "Manual Review"
        }
        manual_status_rows = conn.execute(
            "SELECT id FROM candidates WHERE status = 'Manual Review'"
        ).fetchall()
        for r in manual_status_rows:
            manual_review_ids.add(int(r["id"]))

        candidate_ranking = [
            {
                "candidate_id": int(r["candidate_id"]),
                "candidate_code": format_candidate_code(int(r["candidate_id"])),
                "name": r["full_name"],
                "matching_score": round(float(r["matching_score"]), 1),
                "status": r["status"],
                "job_title": r["job_title"] or "General Role",
            }
            for r in latest_scores[:10]
        ]

        # Aggregate skills across all candidates in SQLite
        skill_counter: Counter[str] = Counter()
        all_skill_rows = conn.execute("SELECT skills_json FROM candidates").fetchall()
        for r in all_skill_rows:
            skills = json_loads_safe(r["skills_json"], [])
            for skill in skills:
                cleaned = str(skill).strip()
                if cleaned:
                    skill_counter[cleaned] += 1

        skills_distribution = [
            {"skill": skill, "count": count}
            for skill, count in skill_counter.most_common(10)
        ]

        recent_activity_rows = conn.execute(
            """
            SELECT
                sr.id,
                sr.candidate_id,
                sr.matching_score,
                sr.needs_manual_review,
                sr.created_at,
                c.full_name AS candidate_name,
                c.status AS candidate_status,
                jd.title AS job_title
            FROM screening_results sr
            INNER JOIN candidates c ON c.id = sr.candidate_id
            LEFT JOIN job_descriptions jd ON jd.id = sr.job_description_id
            ORDER BY sr.id DESC
            LIMIT 8
            """
        ).fetchall()

        recent_activity = [
            {
                "screening_id": int(r["id"]),
                "candidate_id": int(r["candidate_id"]),
                "candidate_code": format_candidate_code(int(r["candidate_id"])),
                "candidate_name": r["candidate_name"],
                "candidate_status": r["candidate_status"],
                "job_title": r["job_title"] or "Target Role",
                "matching_score": round(float(r["matching_score"]), 1),
                "needs_manual_review": bool(r["needs_manual_review"]),
                "created_at": r["created_at"],
            }
            for r in recent_activity_rows
        ]

        recent_jobs_rows = conn.execute(
            """
            SELECT id, title, company_name, location, job_type, experience_level, source, created_at
            FROM job_descriptions
            ORDER BY id DESC
            LIMIT 6
            """
        ).fetchall()

        recent_jobs = [
            {
                "id": int(r["id"]),
                "title": r["title"],
                "company_name": r["company_name"],
                "location": r["location"],
                "job_type": r["job_type"],
                "experience_level": r["experience_level"],
                "source": r["source"],
                "created_at": r["created_at"],
            }
            for r in recent_jobs_rows
        ]

    return {
        "total_resumes_uploaded": int(totals["total_uploaded"] or 0),
        "total_resumes_analysed": total_analysed,
        "shortlisted_candidates": int(totals["shortlisted"] or 0),
        "rejected_candidates": int(totals["rejected"] or 0),
        "average_matching_score": avg_score,
        "candidates_needing_manual_review": len(manual_review_ids),
        "candidate_ranking": candidate_ranking,
        "skills_distribution": skills_distribution,
        "recent_activity": recent_activity,
        "recent_jobs": recent_jobs,
    }


# ---------------------------------------------------------------------------
# Resume Upload & Batch AI Screening
# ---------------------------------------------------------------------------


@app.post("/api/resumes/upload")
async def upload_resumes(
    files: list[UploadFile] = File(...),
    batch_name: str | None = None,
) -> dict[str, Any]:
    """Upload one or more PDF/DOCX resumes, validate & mask PII, and store in SQLite."""
    if not files:
        raise HTTPException(status_code=400, detail="Please attach at least one PDF or DOCX resume.")
    if len(files) > MAX_BATCH_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Batch upload limit exceeded. Maximum {MAX_BATCH_FILES} files per batch.",
        )

    now = utc_now_iso()
    resolved_batch_name = (batch_name or f"Batch Upload ({len(files)} file{'s' if len(files) != 1 else ''})").strip()

    uploaded_candidates: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    with get_connection() as conn:
        batch_cur = conn.execute(
            """
            INSERT INTO screening_batches (batch_name, total_files, analysed_count, average_score, status, created_at)
            VALUES (?, ?, 0, 0.0, 'Uploaded', ?)
            """,
            (resolved_batch_name, len(files), now),
        )
        batch_id = int(batch_cur.lastrowid)

        for upload in files:
            filename = upload.filename or "resume"
            try:
                raw_bytes = await upload.read()
                parsed = validate_and_extract_resume(
                    filename=filename,
                    content=raw_bytes,
                    upload_dir=UPLOAD_DIR,
                    max_size_bytes=MAX_UPLOAD_BYTES,
                )
            except ResumeValidationError as exc:
                errors.append({"filename": Path(filename).name, "error": str(exc)})
                continue
            finally:
                await upload.close()

            cur = conn.execute(
                """
                INSERT INTO candidates (
                    batch_id, full_name, original_filename, stored_filename,
                    file_type, file_size_bytes, masked_text,
                    skills_json, education_json, experience_json,
                    projects_json, certifications_json, experience_years,
                    status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending Analysis', ?, ?)
                """,
                (
                    batch_id,
                    parsed.full_name,
                    parsed.original_filename,
                    parsed.stored_filename,
                    parsed.file_type,
                    parsed.file_size_bytes,
                    parsed.masked_text,
                    json.dumps(parsed.skills),
                    json.dumps(parsed.education),
                    json.dumps(parsed.experience),
                    json.dumps(parsed.projects),
                    json.dumps(parsed.certifications),
                    parsed.experience_years,
                    now,
                    now,
                ),
            )
            candidate_id = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
            uploaded_candidates.append(serialize_candidate_row(row))

        if not uploaded_candidates:
            conn.execute("DELETE FROM screening_batches WHERE id = ?", (batch_id,))
            first_err = errors[0]["error"] if errors else "No valid resumes were processed."
            raise HTTPException(status_code=400, detail=first_err)

        conn.execute(
            "UPDATE screening_batches SET total_files = ? WHERE id = ?",
            (len(uploaded_candidates), batch_id),
        )

    return {
        "batch_id": batch_id,
        "batch_name": resolved_batch_name,
        "uploaded_count": len(uploaded_candidates),
        "candidates": uploaded_candidates,
        "errors": errors,
    }


@app.post("/api/screening/analyze")
async def analyze_screening_batch(request: Request) -> dict[str, Any]:
    """Run Gemini AI analysis on uploaded resumes against a pasted, uploaded, or saved Job Description."""
    content_type = (request.headers.get("content-type") or "").lower()

    jd_text = ""
    job_title_override = ""
    job_description_id: int | None = None
    batch_id: int | None = None
    candidate_ids: list[int] = []

    if "application/json" in content_type:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON request body.") from exc
        jd_text = str(body.get("jd_text") or body.get("job_description") or "").strip()
        job_title_override = str(body.get("job_title") or "").strip()
        if body.get("job_description_id") is not None:
            job_description_id = int(body["job_description_id"])
        if body.get("batch_id") is not None:
            batch_id = int(body["batch_id"])
        raw_cids = body.get("candidate_ids") or []
        candidate_ids = [int(cid) for cid in raw_cids]
    else:
        form = await request.form()
        jd_text = str(form.get("jd_text") or form.get("job_description") or "").strip()
        job_title_override = str(form.get("job_title") or "").strip()
        raw_jd_id = form.get("job_description_id")
        if raw_jd_id not in (None, "", "null"):
            job_description_id = int(str(raw_jd_id))
        raw_batch_id = form.get("batch_id")
        if raw_batch_id not in (None, "", "null"):
            batch_id = int(str(raw_batch_id))
        raw_cids = form.get("candidate_ids")
        if raw_cids:
            raw_str = str(raw_cids).strip()
            if raw_str.startswith("["):
                candidate_ids = [int(x) for x in json.loads(raw_str)]
            else:
                candidate_ids = [int(x.strip()) for x in raw_str.split(",") if x.strip().isdigit()]

        jd_file = form.get("jd_file")
        if jd_file is not None and hasattr(jd_file, "read") and getattr(jd_file, "filename", ""):
            try:
                file_bytes = await jd_file.read()
                jd_text = extract_jd_text_from_file(jd_file.filename, file_bytes, MAX_UPLOAD_BYTES)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            finally:
                await jd_file.close()

    # Load existing JD if job_description_id is supplied without new text
    existing_parsed_jd: ParsedJobRequirements | None = None
    with get_connection() as conn:
        if job_description_id is not None and not jd_text:
            jd_row = conn.execute("SELECT * FROM job_descriptions WHERE id = ?", (job_description_id,)).fetchone()
            if not jd_row:
                raise HTTPException(status_code=404, detail="Selected Job Description was not found.")
            jd_text = jd_row["full_text"]
            parsed_dict = json_loads_safe(jd_row["parsed_requirements_json"], {})
            if parsed_dict and parsed_dict.get("job_title"):
                try:
                    existing_parsed_jd = ParsedJobRequirements.model_validate(parsed_dict)
                except Exception:
                    existing_parsed_jd = None

    if len(jd_text) < 30:
        raise HTTPException(
            status_code=400,
            detail="Please paste or upload a Job Description (minimum 30 characters) before running AI screening.",
        )

    # Resolve target candidate records
    with get_connection() as conn:
        if candidate_ids:
            placeholders = ",".join("?" for _ in candidate_ids)
            candidate_rows = conn.execute(
                f"SELECT * FROM candidates WHERE id IN ({placeholders}) ORDER BY id ASC",
                tuple(candidate_ids),
            ).fetchall()
        elif batch_id is not None:
            candidate_rows = conn.execute(
                "SELECT * FROM candidates WHERE batch_id = ? ORDER BY id ASC",
                (batch_id,),
            ).fetchall()
        else:
            candidate_rows = conn.execute(
                "SELECT * FROM candidates WHERE status = 'Pending Analysis' ORDER BY id ASC"
            ).fetchall()

    if not candidate_rows:
        raise HTTPException(
            status_code=400,
            detail="No resumes found to analyse. Please upload PDF or DOCX resumes first.",
        )

    # Step 1: Analyze JD with Gemini (unless cached)
    if existing_parsed_jd is not None:
        parsed_jd = existing_parsed_jd
        jd_model_used = get_gemini_model()
    else:
        try:
            parsed_jd, jd_model_used = analyze_job_description(jd_text)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if job_title_override:
        parsed_jd.job_title = job_title_override

    now = utc_now_iso()
    with get_connection() as conn:
        if job_description_id is not None:
            conn.execute(
                """
                UPDATE job_descriptions
                SET title = ?, parsed_requirements_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (parsed_jd.job_title, json.dumps(parsed_jd.model_dump()), now, job_description_id),
            )
            active_jd_id = job_description_id
        else:
            jd_cur = conn.execute(
                """
                INSERT INTO job_descriptions (
                    title, required_skills_json, overview, responsibilities_json,
                    required_qualifications_json, preferred_skills_json, full_text,
                    parsed_requirements_json, source, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'uploaded', ?, ?)
                """,
                (
                    parsed_jd.job_title,
                    json.dumps(parsed_jd.required_skills),
                    parsed_jd.role_summary,
                    json.dumps(parsed_jd.key_responsibilities),
                    json.dumps(parsed_jd.education_requirements),
                    json.dumps(parsed_jd.preferred_skills),
                    jd_text,
                    json.dumps(parsed_jd.model_dump()),
                    now,
                    now,
                ),
            )
            active_jd_id = int(jd_cur.lastrowid)

        if batch_id is None:
            batch_cur = conn.execute(
                """
                INSERT INTO screening_batches (
                    job_description_id, batch_name, total_files, analysed_count, average_score, status, created_at
                )
                VALUES (?, ?, ?, 0, 0.0, 'Processing', ?)
                """,
                (active_jd_id, f"Screening: {parsed_jd.job_title}", len(candidate_rows), now),
            )
            active_batch_id = int(batch_cur.lastrowid)
        else:
            active_batch_id = batch_id
            conn.execute(
                "UPDATE screening_batches SET job_description_id = ?, status = 'Processing' WHERE id = ?",
                (active_jd_id, active_batch_id),
            )

    # Step 2: Evaluate each candidate with Gemini (no fabricated fallback if Gemini fails)
    results_payload: list[dict[str, Any]] = []
    scores: list[float] = []

    for c_row in candidate_rows:
        cid = int(c_row["id"])
        analysis, model_used = evaluate_candidate_against_jd(
            masked_resume_text=c_row["masked_text"],
            fallback_name=c_row["full_name"],
            parsed_jd=parsed_jd,
        )

        # Preserve explicit Shortlisted/Rejected status if recruiter already made a decision?
        # For a new screening run, transition Pending/Analysed/Manual Review appropriately.
        new_status = "Manual Review" if analysis.needs_manual_review else "Analysed"
        if c_row["status"] in {"Shortlisted", "Rejected"}:
            new_status = c_row["status"]

        ts = utc_now_iso()
        with get_connection() as conn:
            conn.execute(
                """
                UPDATE candidates
                SET full_name = ?,
                    skills_json = ?,
                    education_json = ?,
                    experience_json = ?,
                    projects_json = ?,
                    certifications_json = ?,
                    experience_years = ?,
                    status = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    analysis.candidate_name,
                    json.dumps(analysis.extracted_skills),
                    json.dumps(analysis.extracted_education),
                    json.dumps(analysis.extracted_experience),
                    json.dumps(analysis.extracted_projects),
                    json.dumps(analysis.extracted_certifications),
                    analysis.estimated_experience_years,
                    new_status,
                    ts,
                    cid,
                ),
            )

            sr_cur = conn.execute(
                """
                INSERT INTO screening_results (
                    batch_id, candidate_id, job_description_id, matching_score,
                    score_breakdown_json, relevant_skills_json, matched_requirements_json,
                    missing_requirements_json, strengths_json, areas_for_evaluation_json,
                    ai_explanation, interview_questions_json, needs_manual_review,
                    review_reason, model_used, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    active_batch_id,
                    cid,
                    active_jd_id,
                    analysis.matching_score,
                    json.dumps(analysis.score_breakdown.model_dump()),
                    json.dumps(analysis.relevant_skills),
                    json.dumps(analysis.matched_requirements),
                    json.dumps(analysis.missing_requirements),
                    json.dumps(analysis.strengths),
                    json.dumps(analysis.areas_for_evaluation),
                    analysis.ai_explanation,
                    json.dumps(analysis.interview_questions),
                    1 if analysis.needs_manual_review else 0,
                    analysis.review_reason,
                    model_used,
                    ts,
                ),
            )
            sr_id = int(sr_cur.lastrowid)

            updated_candidate = conn.execute("SELECT * FROM candidates WHERE id = ?", (cid,)).fetchone()
            sr_row = conn.execute(
                """
                SELECT sr.*, jd.title AS job_title
                FROM screening_results sr
                LEFT JOIN job_descriptions jd ON jd.id = sr.job_description_id
                WHERE sr.id = ?
                """,
                (sr_id,),
            ).fetchone()
            results_payload.append(serialize_candidate_row(updated_candidate, sr_row))
            scores.append(analysis.matching_score)

    # Sort descending by matching_score
    results_payload.sort(key=lambda item: float(item.get("matching_score") or 0.0), reverse=True)
    for idx, item in enumerate(results_payload, start=1):
        item["rank"] = idx

    avg_batch_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    completed_at = utc_now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE screening_batches
            SET analysed_count = ?, average_score = ?, status = 'Completed', completed_at = ?
            WHERE id = ?
            """,
            (len(results_payload), avg_batch_score, completed_at, active_batch_id),
        )

    return {
        "batch_id": active_batch_id,
        "job_description_id": active_jd_id,
        "job_title": parsed_jd.job_title,
        "parsed_job_requirements": parsed_jd.model_dump(),
        "analysed_count": len(results_payload),
        "average_score": avg_batch_score,
        "model_used": jd_model_used,
        "scoring_notice": (
            "Matching scores reflect documented, job-related criteria alignment only and do not guarantee candidate quality."
        ),
        "candidates": results_payload,
    }


# ---------------------------------------------------------------------------
# Candidate Management Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/candidates")
def list_candidates(
    search: str | None = Query(default=None),
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    max_score: float | None = Query(default=None, ge=0.0, le=100.0),
    status: str | None = Query(default=None),
    sort_by: str = Query(default="score_desc"),
    batch_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """List candidates with latest screening scores, filtering, search, and sorting."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                c.*,
                sr.id AS sr_id,
                sr.job_description_id AS sr_job_description_id,
                sr.matching_score AS sr_matching_score,
                sr.score_breakdown_json AS sr_score_breakdown_json,
                sr.relevant_skills_json AS sr_relevant_skills_json,
                sr.matched_requirements_json AS sr_matched_requirements_json,
                sr.missing_requirements_json AS sr_missing_requirements_json,
                sr.strengths_json AS sr_strengths_json,
                sr.areas_for_evaluation_json AS sr_areas_for_evaluation_json,
                sr.ai_explanation AS sr_ai_explanation,
                sr.interview_questions_json AS sr_interview_questions_json,
                sr.needs_manual_review AS sr_needs_manual_review,
                sr.review_reason AS sr_review_reason,
                sr.model_used AS sr_model_used,
                sr.created_at AS sr_created_at,
                jd.title AS job_title,
                (SELECT COUNT(*) FROM recruiter_notes rn WHERE rn.candidate_id = c.id) AS notes_count
            FROM candidates c
            LEFT JOIN (
                SELECT sr1.*
                FROM screening_results sr1
                INNER JOIN (
                    SELECT candidate_id, MAX(id) AS max_id
                    FROM screening_results
                    GROUP BY candidate_id
                ) latest ON sr1.id = latest.max_id
            ) sr ON sr.candidate_id = c.id
            LEFT JOIN job_descriptions jd ON jd.id = sr.job_description_id
            ORDER BY c.id DESC
            """
        ).fetchall()

    candidates: list[dict[str, Any]] = []
    for r in rows:
        cid = int(r["id"])
        item: dict[str, Any] = {
            "id": cid,
            "candidate_id": cid,
            "candidate_code": format_candidate_code(cid),
            "batch_id": r["batch_id"],
            "name": r["full_name"],
            "original_filename": r["original_filename"],
            "file_type": r["file_type"],
            "file_size_bytes": r["file_size_bytes"],
            "skills": json_loads_safe(r["skills_json"], []),
            "education": json_loads_safe(r["education_json"], []),
            "experience": json_loads_safe(r["experience_json"], []),
            "projects": json_loads_safe(r["projects_json"], []),
            "certifications": json_loads_safe(r["certifications_json"], []),
            "experience_years": float(r["experience_years"] or 0.0),
            "status": r["status"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "notes_count": int(r["notes_count"] or 0),
            "matching_score": round(float(r["sr_matching_score"]), 1) if r["sr_id"] is not None else None,
            "score_breakdown": json_loads_safe(r["sr_score_breakdown_json"], {}),
            "relevant_skills": json_loads_safe(r["sr_relevant_skills_json"], []),
            "matched_requirements": json_loads_safe(r["sr_matched_requirements_json"], []),
            "missing_requirements": json_loads_safe(r["sr_missing_requirements_json"], []),
            "strengths": json_loads_safe(r["sr_strengths_json"], []),
            "areas_for_evaluation": json_loads_safe(r["sr_areas_for_evaluation_json"], []),
            "ai_explanation": r["sr_ai_explanation"] or "",
            "interview_questions": json_loads_safe(r["sr_interview_questions_json"], []),
            "needs_manual_review": bool(r["sr_needs_manual_review"]) if r["sr_id"] is not None else False,
            "review_reason": r["sr_review_reason"] or "",
            "job_description_id": r["sr_job_description_id"],
            "job_title": r["job_title"],
            "model_used": r["sr_model_used"],
            "analysed_at": r["sr_created_at"],
        }

        if batch_id is not None and item["batch_id"] != batch_id:
            continue
        if status and status != "All" and item["status"].lower() != status.strip().lower():
            continue
        if min_score is not None:
            if item["matching_score"] is None or item["matching_score"] < min_score:
                continue
        if max_score is not None:
            if item["matching_score"] is None or item["matching_score"] > max_score:
                continue
        if search:
            q = search.strip().lower()
            haystack = " ".join(
                [
                    item["name"],
                    item["candidate_code"],
                    item["original_filename"],
                    item["job_title"] or "",
                    " ".join(item["skills"]),
                    " ".join(item["relevant_skills"]),
                ]
            ).lower()
            if q not in haystack:
                continue

        candidates.append(item)

    if sort_by == "score_asc":
        candidates.sort(key=lambda x: (x["matching_score"] is None, x["matching_score"] or 0.0))
    elif sort_by == "newest":
        candidates.sort(key=lambda x: x["id"], reverse=True)
    elif sort_by == "name":
        candidates.sort(key=lambda x: x["name"].lower())
    else:
        candidates.sort(key=lambda x: (x["matching_score"] is not None, x["matching_score"] or -1.0), reverse=True)

    return {
        "total": len(candidates),
        "candidates": candidates,
    }


@app.get("/api/candidates/{candidate_id}")
def get_candidate_detail(candidate_id: int) -> dict[str, Any]:
    """Return full candidate details, latest AI screening analysis, and recruiter notes."""
    with get_connection() as conn:
        c_row = conn.execute("SELECT * FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        sr_row = conn.execute(
            """
            SELECT sr.*, jd.title AS job_title
            FROM screening_results sr
            LEFT JOIN job_descriptions jd ON jd.id = sr.job_description_id
            WHERE sr.candidate_id = ?
            ORDER BY sr.id DESC
            LIMIT 1
            """,
            (candidate_id,),
        ).fetchone()

        notes_rows = conn.execute(
            "SELECT * FROM recruiter_notes WHERE candidate_id = ? ORDER BY id DESC",
            (candidate_id,),
        ).fetchall()

    return serialize_candidate_row(c_row, sr_row, notes_rows)


@app.put("/api/candidates/{candidate_id}/status")
def update_candidate_status(candidate_id: int, payload: StatusUpdateRequest) -> dict[str, Any]:
    """Update a candidate's recruitment status and optionally add a recruiter note."""
    target_status = payload.status.strip()
    if target_status not in VALID_CANDIDATE_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{target_status}'. Allowed: {', '.join(sorted(VALID_CANDIDATE_STATUSES))}.",
        )

    now = utc_now_iso()
    with get_connection() as conn:
        c_row = conn.execute("SELECT id FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        conn.execute(
            "UPDATE candidates SET status = ?, updated_at = ? WHERE id = ?",
            (target_status, now, candidate_id),
        )

        if payload.note and payload.note.strip():
            conn.execute(
                "INSERT INTO recruiter_notes (candidate_id, author, note, created_at) VALUES (?, 'Recruiter', ?, ?)",
                (candidate_id, payload.note.strip(), now),
            )

    return get_candidate_detail(candidate_id)


@app.post("/api/candidates/{candidate_id}/notes")
def add_candidate_note(candidate_id: int, payload: RecruiterNoteRequest) -> dict[str, Any]:
    """Attach a recruiter evaluation note to a candidate."""
    now = utc_now_iso()
    with get_connection() as conn:
        c_row = conn.execute("SELECT id FROM candidates WHERE id = ?", (candidate_id,)).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        cur = conn.execute(
            "INSERT INTO recruiter_notes (candidate_id, author, note, created_at) VALUES (?, ?, ?, ?)",
            (candidate_id, payload.author.strip(), payload.note.strip(), now),
        )
        note_id = int(cur.lastrowid)
        note_row = conn.execute("SELECT * FROM recruiter_notes WHERE id = ?", (note_id,)).fetchone()

    return {
        "id": int(note_row["id"]),
        "candidate_id": int(note_row["candidate_id"]),
        "author": note_row["author"],
        "note": note_row["note"],
        "created_at": note_row["created_at"],
    }


@app.delete("/api/candidates/{candidate_id}")
def delete_candidate(candidate_id: int) -> dict[str, Any]:
    """Delete candidate record, screening history, notes, and uploaded resume file from disk."""
    with get_connection() as conn:
        c_row = conn.execute(
            "SELECT id, stored_filename, original_filename FROM candidates WHERE id = ?",
            (candidate_id,),
        ).fetchone()
        if not c_row:
            raise HTTPException(status_code=404, detail="Candidate not found.")

        stored_filename = c_row["stored_filename"]
        original_filename = c_row["original_filename"]
        conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))

    delete_stored_resume(stored_filename, UPLOAD_DIR)

    return {
        "deleted": True,
        "candidate_id": candidate_id,
        "original_filename": original_filename,
        "message": "Candidate record and uploaded resume file deleted permanently.",
    }


# ---------------------------------------------------------------------------
# Job Description Generator & Platform Recommender Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/jobs")
def list_job_descriptions() -> dict[str, Any]:
    """List saved and generated job descriptions."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, company_name, required_skills_json, experience_level,
                   salary_range, location, job_type, full_text, platform_recommendations_json,
                   source, created_at, updated_at
            FROM job_descriptions
            ORDER BY id DESC
            LIMIT 30
            """
        ).fetchall()

    jobs = [
        {
            "id": int(r["id"]),
            "title": r["title"],
            "company_name": r["company_name"],
            "required_skills": json_loads_safe(r["required_skills_json"], []),
            "experience_level": r["experience_level"],
            "salary_range": r["salary_range"],
            "location": r["location"],
            "job_type": r["job_type"],
            "full_text": r["full_text"],
            "platform_recommendations": json_loads_safe(r["platform_recommendations_json"], []),
            "source": r["source"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]
    return {"total": len(jobs), "jobs": jobs}


@app.post("/api/jobs/generate")
def api_generate_job(payload: JobGenerationInput) -> dict[str, Any]:
    """Generate a structured Job Description using Google Gemini and store it in SQLite."""
    generated, model_used = generate_job_description(payload)
    full_text = format_jd_as_text(
        company_name=payload.company_name,
        location=payload.location,
        job_type=payload.job_type,
        experience_level=payload.experience_level,
        salary_range=payload.salary_range,
        jd=generated,
    )

    now = utc_now_iso()
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO job_descriptions (
                title, company_name, required_skills_json, experience_level,
                salary_range, location, job_type, overview,
                responsibilities_json, required_qualifications_json,
                preferred_skills_json, benefits_json, application_instructions,
                full_text, source, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'generated', ?, ?)
            """,
            (
                generated.professional_job_title,
                payload.company_name.strip(),
                json.dumps(payload.required_skills),
                payload.experience_level.strip(),
                payload.salary_range.strip(),
                payload.location.strip(),
                payload.job_type.strip(),
                generated.job_overview,
                json.dumps(generated.responsibilities),
                json.dumps(generated.required_qualifications),
                json.dumps(generated.preferred_skills),
                json.dumps(generated.benefits),
                generated.application_instructions,
                full_text,
                now,
                now,
            ),
        )
        job_id = int(cur.lastrowid)

    return {
        "job_description_id": job_id,
        "model_used": model_used,
        "company_name": payload.company_name,
        "location": payload.location,
        "job_type": payload.job_type,
        "experience_level": payload.experience_level,
        "salary_range": payload.salary_range,
        "required_skills": payload.required_skills,
        **generated.model_dump(),
        "full_text": full_text,
    }


@app.put("/api/jobs/{job_id}")
def api_update_job(job_id: int, payload: JobUpdateRequest) -> dict[str, Any]:
    """Save recruiter edits to a generated or uploaded Job Description."""
    now = utc_now_iso()
    with get_connection() as conn:
        row = conn.execute("SELECT id FROM job_descriptions WHERE id = ?", (job_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Job description not found.")
        conn.execute(
            "UPDATE job_descriptions SET title = ?, full_text = ?, updated_at = ? WHERE id = ?",
            (payload.title.strip(), payload.full_text.strip(), now, job_id),
        )
    return {"id": job_id, "title": payload.title.strip(), "full_text": payload.full_text.strip(), "updated_at": now}


@app.post("/api/jobs/recommend-platforms")
def api_recommend_platforms(payload: PlatformRecommendRequest) -> dict[str, Any]:
    """Recommend recruitment platforms (LinkedIn, Naukri, Indeed, Internshala, Wellfound) for a JD."""
    jd_text = (payload.jd_text or "").strip()

    if payload.job_description_id is not None and not jd_text:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT full_text FROM job_descriptions WHERE id = ?",
                (payload.job_description_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Job description not found.")
            jd_text = row["full_text"]

    if len(jd_text) < 30:
        raise HTTPException(
            status_code=400,
            detail="Please provide or generate a Job Description (at least 30 characters) before requesting platform recommendations.",
        )

    try:
        recommendation_data, _ = recommend_platforms_for_jd(jd_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if payload.job_description_id is not None:
        with get_connection() as conn:
            conn.execute(
                "UPDATE job_descriptions SET platform_recommendations_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(recommendation_data["platforms"]), utc_now_iso(), payload.job_description_id),
            )

    return recommendation_data


# ---------------------------------------------------------------------------
# Static Frontend Routes
# ---------------------------------------------------------------------------


if (FRONTEND_DIR / "css").is_dir():
    app.mount("/css", StaticFiles(directory=str(FRONTEND_DIR / "css")), name="css")
if (FRONTEND_DIR / "js").is_dir():
    app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")
if FRONTEND_DIR.is_dir():
    app.mount("/frontend", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#8b5cf6"/><stop offset="100%" stop-color="#06b6d4"/>'
        '</linearGradient></defs><rect width="64" height="64" rx="14" fill="url(#g)"/>'
        '<text x="50%" y="56%" text-anchor="middle" fill="#fff" font-size="34" font-family="sans-serif" font-weight="bold">H</text>'
        '</svg>'
    )
    return Response(content=svg, media_type="image/svg+xml")


@app.api_route("/", methods=["GET", "HEAD"])
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/{page_name}/", include_in_schema=False)
def redirect_trailing_slash(page_name: str) -> RedirectResponse:
    clean_name = page_name.removesuffix(".html")
    allowed = {"index", "dashboard", "screening", "candidates", "job-generator"}
    if clean_name not in allowed:
        raise HTTPException(status_code=404, detail="Page not found.")
    return RedirectResponse(url=f"/{clean_name}.html", status_code=307)


@app.get("/{page_name}.html")
@app.get("/{page_name}")
def serve_html_page(page_name: str) -> FileResponse:
    clean_name = page_name.removesuffix(".html")
    allowed = {"index", "dashboard", "screening", "candidates", "job-generator"}
    if clean_name not in allowed:
        raise HTTPException(status_code=404, detail="Page not found.")
    target = FRONTEND_DIR / f"{clean_name}.html"
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Page file missing.")
    return FileResponse(str(target))
