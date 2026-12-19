"""Job platform recommendation engine distinguishing AI guidance from verified platform facts."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ai_client import generate_structured_json
from resume_parser import sanitize_for_prompt


# Verified baseline metadata for each supported recruitment platform (non-AI factual reference)
VERIFIED_PLATFORM_FACTS: dict[str, dict[str, str]] = {
    "LinkedIn": {
        "verified_focus": "Global professional networking and corporate/tech recruiting platform supporting job postings, recruiter search, and company career pages.",
        "official_url": "https://www.linkedin.com/jobs/",
    },
    "Naukri": {
        "verified_focus": "Major Indian recruitment portal focused on full-time corporate, IT, engineering, and experienced professional hiring across India.",
        "official_url": "https://www.naukri.com/",
    },
    "Indeed": {
        "verified_focus": "High-volume global job aggregator and job board supporting hourly, entry-level, mid-career, and specialized roles across industries.",
        "official_url": "https://www.indeed.com/",
    },
    "Internshala": {
        "verified_focus": "India-centric career platform specializing in internships, fresher hiring, and campus/early-career talent.",
        "official_url": "https://internshala.com/",
    },
    "Wellfound": {
        "verified_focus": "Startup-focused hiring platform (formerly AngelList Talent) connecting early-stage and growth startups with tech, product, and GTM talent.",
        "official_url": "https://wellfound.com/",
    },
}


class PlatformRecommendationItem(BaseModel):
    platform_name: str = Field(..., description="One of LinkedIn, Naukri, Indeed, Internshala, Wellfound.")
    fit_priority: str = Field(..., description="High, Medium, or Low fit for this specific role.")
    why_recommended: str = Field(..., min_length=15, description="AI rationale tailored to the job description.")
    suitable_candidate_type: str = Field(..., min_length=10, description="Type of candidates likely to respond on this platform.")
    relevant_job_categories: list[str] = Field(..., min_length=1, max_length=6)


class PlatformRecommendationResponse(BaseModel):
    recommendations: list[PlatformRecommendationItem] = Field(..., min_length=5, max_length=5)


_SYSTEM_INSTRUCTION = """You are a strategic talent acquisition advisor.
Evaluate the provided Job Description and recommend how well each of these 5 recruitment platforms fits the role:
1. LinkedIn
2. Naukri
3. Indeed
4. Internshala
5. Wellfound

Rules:
- Return exactly one entry for each of the 5 platforms listed above, ordered from best fit to lowest fit for this role.
- Tailor why_recommended, suitable_candidate_type, and relevant_job_categories specifically to the role's seniority, skills, job type, and location.
- Never claim that the job has been posted or published on any platform.
- Never fabricate live pricing, applicant counts, or guaranteed hiring metrics."""


def recommend_platforms_for_jd(jd_text: str) -> tuple[dict, str]:
    """Generate AI platform recommendations paired with verified platform facts."""
    cleaned = jd_text.strip()
    if len(cleaned) < 30:
        raise ValueError("Job description text must be at least 30 characters to recommend platforms.")

    safe_jd = sanitize_for_prompt(cleaned[:10000])
    prompt = (
        "Analyze this Job Description and evaluate all 5 platforms (LinkedIn, Naukri, Indeed, Internshala, Wellfound).\n\n"
        "<JOB_DESCRIPTION_DATA>\n"
        f"{safe_jd}\n"
        "</JOB_DESCRIPTION_DATA>"
    )

    ai_result, model_name = generate_structured_json(
        system_instruction=_SYSTEM_INSTRUCTION,
        user_prompt=prompt,
        response_model=PlatformRecommendationResponse,
        temperature=0.2,
    )

    # Enrich each AI item with verified factual metadata and explicit non-auto-publish notice
    enriched: list[dict] = []
    seen: set[str] = set()
    for item in ai_result.recommendations:
        canonical = _canonical_platform_name(item.platform_name)
        seen.add(canonical)
        facts = VERIFIED_PLATFORM_FACTS.get(canonical, {})
        enriched.append(
            {
                "platform_name": canonical,
                "fit_priority": item.fit_priority,
                "why_recommended": item.why_recommended,
                "suitable_candidate_type": item.suitable_candidate_type,
                "relevant_job_categories": item.relevant_job_categories,
                "verified_platform_features": facts.get(
                    "verified_focus", "External job board requiring manual posting by your HR team."
                ),
                "official_url": facts.get("official_url", ""),
                "published_status": "Not published — manual posting required",
            }
        )

    # Ensure all 5 required platforms are present even if model spelled one differently
    for required_name, facts in VERIFIED_PLATFORM_FACTS.items():
        if required_name not in seen:
            enriched.append(
                {
                    "platform_name": required_name,
                    "fit_priority": "Low",
                    "why_recommended": f"AI evaluation did not prioritize {required_name} as a primary channel for this role.",
                    "suitable_candidate_type": "General applicants aligned with platform audience.",
                    "relevant_job_categories": ["General"],
                    "verified_platform_features": facts["verified_focus"],
                    "official_url": facts["official_url"],
                    "published_status": "Not published — manual posting required",
                }
            )

    return {
        "platforms": enriched,
        "disclaimer": (
            "AI Recommendations vs. Verified Facts: Priority ratings and rationale are AI-generated guidance "
            "based on your job description. Verified platform descriptions reflect general platform scope. "
            "HireGenius AI does NOT automatically publish jobs to any external platform."
        ),
        "auto_published": False,
        "model_used": model_name,
    }, model_name


def _canonical_platform_name(name: str) -> str:
    lower = name.strip().lower()
    for canonical in VERIFIED_PLATFORM_FACTS:
        if canonical.lower() in lower:
            return canonical
    return name.strip()
