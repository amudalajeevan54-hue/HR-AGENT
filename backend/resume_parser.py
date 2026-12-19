"""Secure PDF/DOCX resume validation, text extraction, PII masking, and baseline section parsing."""

from __future__ import annotations

import io
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import docx
import pymupdf

ALLOWED_EXTENSIONS = {".pdf", ".docx"}

# Common technical & professional skills lexicon for deterministic baseline extraction
BASELINE_SKILLS = [
    "Python", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go", "Rust", "Ruby", "PHP",
    "SQL", "PostgreSQL", "MySQL", "SQLite", "MongoDB", "Redis", "Oracle", "Snowflake",
    "FastAPI", "Django", "Flask", "Spring Boot", "Node.js", "Express", "React", "Next.js",
    "Angular", "Vue.js", "HTML5", "CSS3", "Tailwind CSS", "Bootstrap",
    "AWS", "Azure", "GCP", "Google Cloud", "Docker", "Kubernetes", "Terraform", "CI/CD",
    "Git", "GitHub Actions", "Jenkins", "Linux", "REST API", "GraphQL", "Microservices",
    "Machine Learning", "Deep Learning", "NLP", "LLM", "Generative AI", "LangChain",
    "TensorFlow", "PyTorch", "Scikit-learn", "Pandas", "NumPy", "Data Analysis",
    "Power BI", "Tableau", "Excel", "Spark", "Airflow", "Kafka",
    "Agile", "Scrum", "Jira", "Product Management", "UI/UX", "Figma",
    "Selenium", "Playwright", "Pytest", "Unit Testing", "Cybersecurity",
    "HR", "Recruitment", "Talent Acquisition", "ATS", "Stakeholder Management",
]

SECTION_HEADERS = {
    "skills": {"skills", "technical skills", "core competencies", "technologies", "tools & technologies", "key skills"},
    "education": {"education", "academic background", "qualifications", "academic qualifications"},
    "experience": {"experience", "work experience", "professional experience", "employment history", "career history", "internships"},
    "projects": {"projects", "key projects", "personal projects", "academic projects", "notable projects"},
    "certifications": {"certifications", "certificates", "licenses & certifications", "training & certifications"},
}


class ResumeValidationError(ValueError):
    """Raised when an uploaded resume fails security, size, format, or text extraction checks."""


@dataclass
class ParsedResume:
    original_filename: str
    stored_filename: str
    file_type: str
    file_size_bytes: int
    full_name: str
    masked_text: str
    skills: list[str]
    education: list[str]
    experience: list[str]
    projects: list[str]
    certifications: list[str]
    experience_years: float


def validate_and_extract_resume(
    *,
    filename: str,
    content: bytes,
    upload_dir: Path,
    max_size_bytes: int,
) -> ParsedResume:
    """Validate file type/size/magic bytes, extract text, mask PII, and save securely."""
    safe_orig_name = Path(filename or "resume").name
    ext = Path(safe_orig_name).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        raise ResumeValidationError(
            f"Unsupported file type for '{safe_orig_name}'. Only PDF and DOCX resumes are permitted."
        )

    file_size = len(content)
    if file_size == 0:
        raise ResumeValidationError(f"Uploaded file '{safe_orig_name}' is empty.")
    if file_size > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise ResumeValidationError(
            f"File '{safe_orig_name}' exceeds the {max_mb:.1f} MB upload limit."
        )

    if ext == ".pdf":
        if not content.startswith(b"%PDF"):
            raise ResumeValidationError(
                f"File '{safe_orig_name}' does not have a valid PDF signature."
            )
        raw_text = _extract_pdf_text(content, safe_orig_name)
    else:
        if not content.startswith(b"PK\x03\x04"):
            raise ResumeValidationError(
                f"File '{safe_orig_name}' does not have a valid DOCX archive signature."
            )
        raw_text = _extract_docx_text(content, safe_orig_name)

    cleaned_text = _normalize_text(raw_text)
    if len(cleaned_text.strip()) < 30:
        raise ResumeValidationError(
            f"Could not extract sufficient readable text from '{safe_orig_name}'. "
            "Scanned image-only PDFs without OCR text are not supported."
        )

    # Extract candidate name before masking emails/lines, using only non-PII top header lines
    candidate_name = _infer_candidate_name(cleaned_text, safe_orig_name)

    # Mask PII & protected characteristics before storing or sending to Gemini
    masked_text = mask_pii_and_protected_attributes(cleaned_text)
    sanitized_text = sanitize_for_prompt(masked_text)

    sections = _extract_sections_baseline(sanitized_text)
    skills = _extract_skills_baseline(sanitized_text)
    exp_years = _estimate_experience_years(sanitized_text)

    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid.uuid4().hex}{ext}"
    target_path = (upload_dir / stored_filename).resolve()
    if target_path.parent != upload_dir.resolve():
        raise ResumeValidationError("Invalid storage path resolved.")
    target_path.write_bytes(content)

    return ParsedResume(
        original_filename=safe_orig_name,
        stored_filename=stored_filename,
        file_type=ext.lstrip("."),
        file_size_bytes=file_size,
        full_name=candidate_name,
        masked_text=sanitized_text,
        skills=skills,
        education=sections["education"],
        experience=sections["experience"],
        projects=sections["projects"],
        certifications=sections["certifications"],
        experience_years=exp_years,
    )


def _extract_pdf_text(content: bytes, filename: str) -> str:
    """Extract text from PDF pages using PyMuPDF without loading images."""
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise ResumeValidationError(f"Failed to open PDF '{filename}': invalid or corrupted file.") from exc

    pages_text: list[str] = []
    try:
        if doc.needs_pass:
            raise ResumeValidationError(f"PDF '{filename}' is password-protected and cannot be parsed.")
        for page in doc:
            pages_text.append(page.get_text("text"))
    finally:
        doc.close()
    return "\n".join(pages_text)


def _extract_docx_text(content: bytes, filename: str) -> str:
    """Extract paragraph and table text from DOCX using python-docx."""
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise ResumeValidationError(f"Failed to open DOCX '{filename}': invalid or corrupted file.") from exc

    parts: list[str] = []
    for para in document.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())

    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(dict.fromkeys(cells)))

    return "\n".join(parts)


def _normalize_text(text: str) -> str:
    """Normalize whitespace and strip non-printable control characters."""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\ufeff]", " ", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    # Collapse excessive blank lines
    normalized_lines: list[str] = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run <= 1:
                normalized_lines.append("")
        else:
            blank_run = 0
            normalized_lines.append(line)
    return "\n".join(normalized_lines).strip()


def mask_pii_and_protected_attributes(text: str) -> str:
    """Mask email addresses, phone numbers, IDs, and protected demographic attributes."""
    masked = text

    # Emails
    masked = re.sub(
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "[EMAIL_REDACTED]",
        masked,
    )

    # Phone numbers (international + domestic, 10-15 digits with separators, avoiding year ranges)
    masked = re.sub(
        r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,5}\)[\s.-]?|\d{3,5}[\s.-])\d{3,5}[\s.-]?\d{3,5}(?!\d)",
        "[PHONE_REDACTED]",
        masked,
    )
    masked = re.sub(r"(?<!\d)(?:\+?\d{10,14})(?!\d)", "[PHONE_REDACTED]", masked)

    # National IDs / SSN / Aadhaar / PAN patterns
    masked = re.sub(r"\b\d{3}-\d{2}-\d{4}\b", "[ID_REDACTED]", masked)
    masked = re.sub(r"\b\d{4}\s\d{4}\s\d{4}\b", "[ID_REDACTED]", masked)
    masked = re.sub(r"\b[A-Z]{5}\d{4}[A-Z]\b", "[ID_REDACTED]", masked)

    # Redact explicit demographic / personal info labeled lines
    protected_labels = (
        r"(?:date\s+of\s+birth|d\.?o\.?b\.?|age|gender|sex|religion|caste|ethnicity|"
        r"marital\s+status|nationality|disability|father'?s\s+name|mother'?s\s+name|"
        r"permanent\s+address|residential\s+address|home\s+address|address|passport\s+no)"
    )
    masked = re.sub(
        rf"(?im)^\s*{protected_labels}\s*[:\-]\s*.*$",
        "[PERSONAL_OR_PROTECTED_INFO_REDACTED]",
        masked,
    )

    return masked


def sanitize_for_prompt(text: str) -> str:
    """Neutralize XML-style prompt delimiter tags so untrusted resume text cannot break out."""
    sanitized = text.replace("<", "[").replace(">", "]")
    return sanitized


def _infer_candidate_name(cleaned_text: str, fallback_filename: str) -> str:
    """Infer candidate display name from top lines of resume or filename fallback."""
    lines = [ln.strip() for ln in cleaned_text.split("\n") if ln.strip()]
    skip_words = {"resume", "curriculum vitae", "cv", "profile", "summary", "contact", "skills"}

    for line in lines[:6]:
        lower = line.lower()
        if any(tok in lower for tok in ("@", "http", "www.", "linkedin", "github", "+")):
            continue
        if lower in skip_words or any(lower.startswith(w + ":") for w in ("email", "phone", "mobile", "address")):
            continue
        # Remove trailing pipe/contact separators if name is on the same line
        candidate = re.split(r"\s*[|•·]\s*", line)[0].strip()
        words = candidate.split()
        if 1 <= len(words) <= 4 and len(candidate) <= 48 and not re.search(r"\d{3,}", candidate):
            return candidate

    stem = Path(fallback_filename).stem
    stem = re.sub(r"[_\-]+", " ", stem).strip()
    stem = re.sub(r"\b(resume|cv|updated|final|v\d+)\b", "", stem, flags=re.IGNORECASE).strip()
    return stem.title() if stem else "Candidate"


def _extract_skills_baseline(text: str) -> list[str]:
    """Extract recognized skills deterministically from resume text."""
    found: list[str] = []
    lower_text = text.lower()
    for skill in BASELINE_SKILLS:
        pattern = r"(?<![A-Za-z0-9])" + re.escape(skill.lower()) + r"(?![A-Za-z0-9])"
        if re.search(pattern, lower_text):
            found.append(skill)
    return found[:30]


def _extract_sections_baseline(text: str) -> dict[str, list[str]]:
    """Split resume text into coarse sections as fallback/baseline before AI analysis."""
    sections: dict[str, list[str]] = {
        "education": [],
        "experience": [],
        "projects": [],
        "certifications": [],
    }
    current_section: str | None = None

    for raw_line in text.split("\n"):
        line = raw_line.strip(" \t•-*")
        if not line:
            continue
        normalized_header = re.sub(r"[:\-_]+$", "", line.lower()).strip()

        matched_header = None
        for sec_name, aliases in SECTION_HEADERS.items():
            if normalized_header in aliases:
                matched_header = sec_name
                break

        if matched_header:
            current_section = matched_header if matched_header in sections else None
            continue

        if current_section and len(sections[current_section]) < 8:
            if "[PERSONAL_OR_PROTECTED_INFO_REDACTED]" not in line:
                sections[current_section].append(line[:240])

    return sections


def _estimate_experience_years(text: str) -> float:
    """Estimate total years of experience if explicitly mentioned in the resume."""
    matches = re.findall(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?experience", text, flags=re.IGNORECASE)
    if matches:
        try:
            vals = [float(m) for m in matches if float(m) <= 45]
            if vals:
                return round(max(vals), 1)
        except ValueError:
            pass
    return 0.0


def delete_stored_resume(stored_filename: str, upload_dir: Path) -> None:
    """Safely remove an uploaded resume file from disk if it exists."""
    if not stored_filename:
        return
    safe_name = Path(stored_filename).name
    target = (upload_dir / safe_name).resolve()
    if target.parent == upload_dir.resolve() and target.is_file():
        target.unlink(missing_ok=True)
