"""AI Job Description generator using Google Gemini structured outputs."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ai_client import generate_structured_json
from resume_parser import sanitize_for_prompt


class JobGenerationInput(BaseModel):
    job_title: str = Field(..., min_length=2, max_length=150)
    company_name: str = Field(..., min_length=1, max_length=150)
    required_skills: list[str] = Field(..., min_length=1)
    experience_level: str = Field(..., min_length=2, max_length=100)
    salary_range: str = Field(default="Competitive / Based on experience", max_length=120)
    location: str = Field(..., min_length=2, max_length=120)
    job_type: str = Field(..., min_length=2, max_length=80)


class GeneratedJobDescription(BaseModel):
    professional_job_title: str = Field(..., min_length=2)
    job_overview: str = Field(..., min_length=30)
    responsibilities: list[str] = Field(..., min_length=4, max_length=10)
    required_qualifications: list[str] = Field(..., min_length=3, max_length=10)
    preferred_skills: list[str] = Field(..., min_length=2, max_length=8)
    benefits: list[str] = Field(..., min_length=3, max_length=8)
    application_instructions: str = Field(..., min_length=20)


_SYSTEM_INSTRUCTION = """You are a senior HR strategist and technical recruiter.
Generate an inclusive, clear, enterprise-grade Job Description based strictly on the provided role parameters.
Fairness & quality rules:
- Use bias-free, inclusive language without age, gender, or demographic preferences.
- Clearly separate required qualifications from preferred skills.
- Keep responsibilities concrete and measurable.
- Do not fabricate unrealistic perks not aligned with standard corporate/startup offerings; keep benefits realistic and clearly phrased."""


def generate_job_description(payload: JobGenerationInput) -> tuple[GeneratedJobDescription, str]:
    """Generate a structured, editable Job Description via Gemini."""
    skills_str = ", ".join(sanitize_for_prompt(s.strip()) for s in payload.required_skills if s.strip())
    prompt = (
        "Create a complete, structured Job Description using these parameters:\n"
        f"- Job Title: {sanitize_for_prompt(payload.job_title)}\n"
        f"- Company Name: {sanitize_for_prompt(payload.company_name)}\n"
        f"- Required Skills: {skills_str}\n"
        f"- Experience Level: {sanitize_for_prompt(payload.experience_level)}\n"
        f"- Salary Range: {sanitize_for_prompt(payload.salary_range or 'Competitive')}\n"
        f"- Location: {sanitize_for_prompt(payload.location)}\n"
        f"- Job Type: {sanitize_for_prompt(payload.job_type)}\n"
    )

    return generate_structured_json(
        system_instruction=_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        response_model=GeneratedJobDescription,
        temperature=0.35,
    )


def format_jd_as_text(
    *,
    company_name: str,
    location: str,
    job_type: str,
    experience_level: str,
    salary_range: str,
    jd: GeneratedJobDescription,
) -> str:
    """Render a GeneratedJobDescription into a clean plain-text document for editing/screening."""
    lines = [
        f"{jd.professional_job_title}",
        f"Company: {company_name} | Location: {location} | Type: {job_type}",
        f"Experience Level: {experience_level} | Compensation: {salary_range}",
        "",
        "JOB OVERVIEW",
        jd.job_overview,
        "",
        "KEY RESPONSIBILITIES",
        *[f"- {item}" for item in jd.responsibilities],
        "",
        "REQUIRED QUALIFICATIONS",
        *[f"- {item}" for item in jd.required_qualifications],
        "",
        "PREFERRED SKILLS",
        *[f"- {item}" for item in jd.preferred_skills],
        "",
        "BENEFITS & PERKS",
        *[f"- {item}" for item in jd.benefits],
        "",
        "HOW TO APPLY",
        jd.application_instructions,
    ]
    return "\n".join(lines)
