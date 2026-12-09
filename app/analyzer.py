"""Hybrid resume analysis engine (advanced local ATS/NLP analyzer + optional Gemini/OpenAI LLM mode)."""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from typing import Any
from urllib.parse import quote_plus

import httpx

from app.jobs_catalog import JOB_ROLES, SKILL_SYNONYMS, JobRole
from app.prompts import (
    CAREER_COACH_SYSTEM_PROMPT,
    RESUME_ANALYSIS_SYSTEM_PROMPT,
    build_coach_prompt,
    build_resume_analysis_prompt,
)

STRONG_VERBS = {
    "accelerated", "architected", "automated", "built", "consolidated", "created",
    "decreased", "delivered", "designed", "developed", "drove", "engineered",
    "established", "expanded", "generated", "implemented", "improved", "increased",
    "launched", "led", "mentored", "migrated", "modernized", "optimized",
    "orchestrated", "pioneered", "reduced", "refactored", "scaled", "shipped",
    "spearheaded", "streamlined", "transformed",
}

WEAK_PHRASES = (
    "responsible for",
    "worked on",
    "helped with",
    "assisted with",
    "duties included",
    "tasked with",
    "involved in",
    "participated in",
    "handled",
    "did ",
)

CLICHE_PHRASES = (
    "hardworking",
    "hard-working",
    "team player",
    "go-getter",
    "self-starter",
    "detail-oriented",
    "detail oriented",
    "think outside the box",
    "synergy",
    "fast learner",
    "dynamic personality",
    "results-driven",
)

SECTION_PATTERNS: dict[str, tuple[str, ...]] = {
    "Summary / Objective": ("summary", "profile", "objective", "about me", "professional summary"),
    "Experience": ("experience", "work experience", "employment", "work history", "career history", "internships"),
    "Projects": ("projects", "key projects", "academic projects", "personal projects"),
    "Skills": ("skills", "technical skills", "core competencies", "technologies", "tech stack"),
    "Education": ("education", "academic background", "qualifications", "degree"),
    "Certifications": ("certifications", "certificates", "licenses", "awards", "achievements"),
}

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "will", "have", "has",
    "are", "was", "were", "been", "being", "into", "about", "using", "such", "more",
    "than", "also", "other", "over", "under", "must", "should", "able", "work", "team",
    "years", "year", "experience", "strong", "knowledge", "skills", "ability", "role",
    "company", "including", "preferred", "required", "plus", "good", "excellent",
}


def _contains_term(text_lower: str, term: str) -> bool:
    """Match a skill term using safe word/symbol boundaries."""
    escaped = re.escape(term.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def detect_skills(text: str) -> list[str]:
    """Extract canonical skills detected in resume or job description text."""
    text_lower = text.lower()
    found: list[str] = []
    for canonical, synonyms in SKILL_SYNONYMS.items():
        if any(_contains_term(text_lower, syn) for syn in synonyms):
            found.append(canonical)
    return found


def _extract_contact_signals(text: str) -> dict[str, bool]:
    """Check presence of key contact details and professional links."""
    has_email = bool(re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
    has_phone = bool(re.search(r"(?:\+?\d[\d\s\-().]{7,}\d)", text))
    has_linkedin = "linkedin.com" in text.lower()
    has_portfolio = any(
        token in text.lower()
        for token in ("github.com", "gitlab.com", "portfolio", "behance.net", "dribbble.com", "https://", "http://")
    )
    return {
        "email": has_email,
        "phone": has_phone,
        "linkedin": has_linkedin,
        "portfolio": has_portfolio,
    }


def _detect_sections(text: str) -> dict[str, bool]:
    """Detect standard resume section headings."""
    lines = [line.strip().lower().rstrip(":") for line in text.splitlines() if line.strip()]
    results: dict[str, bool] = {}
    for section_name, keywords in SECTION_PATTERNS.items():
        found = any(
            line in keywords
            or any(line.startswith(kw + " ") or line.endswith(" " + kw) for kw in keywords)
            for line in lines
            if len(line) <= 45
        )
        results[section_name] = found
    return results


def _estimate_experience_level(text: str) -> str:
    """Estimate candidate seniority from explicit years or role titles."""
    lower = text.lower()
    year_matches = [int(y) for y in re.findall(r"(\d+)\+?\s*(?:years|yrs)\s+(?:of\s+)?experience", lower)]
    max_years = max(year_matches) if year_matches else 0

    if max_years >= 6 or any(t in lower for t in ("staff ", "principal ", "architect", "director", "vp ", "head of")):
        return "Senior / Lead"
    if max_years >= 3 or any(t in lower for t in ("senior ", "sr.", "lead ")):
        return "Mid to Senior"
    if max_years >= 1:
        return "Mid-Level"
    if any(t in lower for t in ("intern", "internship", "fresher", "graduate", "b.tech", "bachelor", "student")):
        return "Entry-Level / Junior"
    return "Entry to Mid-Level"


def _extract_bullets_and_lines(text: str) -> list[str]:
    """Return candidate bullet/accomplishment lines from resume text."""
    bullets: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        cleaned = re.sub(r"^[•\-*▪◦>\d.)]+\s*", "", line).strip()
        if len(cleaned.split()) >= 5:
            bullets.append(cleaned)
    return bullets


def _has_quantified_metric(line: str) -> bool:
    """Check if a resume line contains numbers, percentages, currency, or scale."""
    return bool(
        re.search(
            r"(\d+(?:\.\d+)?%|\$\s?\d+|\d+\+?\s*(?:users|customers|clients|ms|sec|hours|days|projects|models|endpoints|requests|k|m\b|x\b))",
            line.lower(),
        )
    )


def _generate_bullet_rewrites(bullets: list[str]) -> list[dict[str, str]]:
    """Find weak or unquantified lines and craft concrete before/after rewrites."""
    rewrites: list[dict[str, str]] = []
    seen: set[str] = set()

    for line in bullets:
        lower = line.lower()
        is_weak_phrase = any(phrase in lower for phrase in WEAK_PHRASES)
        lacks_metric = not _has_quantified_metric(line)
        first_word = re.sub(r"[^a-z]", "", lower.split()[0]) if lower.split() else ""
        starts_weak = first_word not in STRONG_VERBS

        if (is_weak_phrase or (starts_weak and lacks_metric)) and len(line) <= 180 and line not in seen:
            seen.add(line)
            improved = line
            for phrase in WEAK_PHRASES:
                if lower.startswith(phrase):
                    remainder = line[len(phrase):].strip(" :,-")
                    improved = f"Engineered and delivered {remainder}"
                    break
            if improved == line and starts_weak:
                improved = f"Developed and optimized {line[0].lower() + line[1:]}"
            if lacks_metric:
                improved = improved.rstrip(".") + ", improving efficiency/reliability by [X]% and serving [Y]+ users."

            reason = (
                "Replaces passive phrasing with a strong action verb and adds measurable impact ([X]%, [Y]+)."
                if is_weak_phrase
                else "Leads with a strong action verb and prompts you to quantify scope or business outcome."
            )
            rewrites.append(
                {
                    "original": line,
                    "improved": improved,
                    "reason": reason,
                }
            )
        if len(rewrites) >= 3:
            break

    if not rewrites and bullets:
        sample = bullets[0][:140]
        rewrites.append(
            {
                "original": sample,
                "improved": f"Spearheaded {sample[0].lower() + sample[1:].rstrip('.')}, cutting turnaround time by [X]% across [N] stakeholders.",
                "reason": "Demonstrates ownership and pairs technical execution with a clear business metric.",
            }
        )
    return rewrites


def _extract_jd_keywords(job_description: str, resume_text: str) -> list[str]:
    """Identify important skills/keywords from the job description missing in the resume."""
    if not job_description.strip():
        return []

    jd_skills = detect_skills(job_description)
    resume_skills = set(detect_skills(resume_text))
    missing = [s for s in jd_skills if s not in resume_skills]

    resume_lower = resume_text.lower()
    word_counts: dict[str, int] = {}
    for token in re.findall(r"\b[a-zA-Z][a-zA-Z0-9+#.-]{2,20}\b", job_description.lower()):
        if token in STOPWORDS or token.isdigit():
            continue
        word_counts[token] = word_counts.get(token, 0) + 1

    extra_terms = [
        term for term, count in sorted(word_counts.items(), key=lambda item: -item[1])
        if count >= 2 and term not in resume_lower and term.title() not in missing
    ]
    for term in extra_terms[:6]:
        missing.append(term)

    return missing[:12]


def _build_job_links(title: str) -> dict[str, str]:
    """Generate direct search links for major job boards."""
    query = quote_plus(title)
    return {
        "linkedin": f"https://www.linkedin.com/jobs/search/?keywords={query}",
        "indeed": f"https://www.indeed.com/jobs?q={query}",
        "wellfound": f"https://wellfound.com/jobs?query={query}",
    }


def _readiness_tier(match_percent: int) -> str:
    if match_percent >= 80:
        return "Ready Now"
    if match_percent >= 60:
        return "Strong Contender"
    return "Stretch Role"


def _score_job_match(
    role: JobRole,
    candidate_skills: set[str],
    target_role: str,
    candidate_level: str,
) -> dict[str, Any]:
    """Score how well a candidate matches a curated job role."""
    core_matched = [s for s in role.core_skills if s in candidate_skills]
    bonus_matched = [s for s in role.bonus_skills if s in candidate_skills]
    core_missing = [s for s in role.core_skills if s not in candidate_skills]
    bonus_missing = [s for s in role.bonus_skills if s not in candidate_skills]

    core_ratio = len(core_matched) / max(len(role.core_skills), 1)
    bonus_ratio = len(bonus_matched) / max(len(role.bonus_skills), 1)

    raw_score = (core_ratio * 75.0) + (bonus_ratio * 25.0)
    if target_role and any(word in role.title.lower() for word in target_role.lower().split() if len(word) > 2):
        raw_score = min(98.0, raw_score + 6.0)

    match_percent = int(round(min(96, max(18, raw_score))))
    readiness = _readiness_tier(match_percent)
    matched_skills = core_matched + bonus_matched
    skills_to_add = (core_missing + bonus_missing)[:4]

    if core_matched:
        why = (
            f"Matches {len(core_matched)}/{len(role.core_skills)} core skills "
            f"({', '.join(core_matched[:3])}) for {role.title}."
        )
    else:
        why = f"Transferable adjacent background; building {', '.join(core_missing[:2])} would unlock this role."

    strength_snippet = ", ".join(matched_skills[:3]) if matched_skills else "problem-solving and execution"
    gap_note = f" while ramping up on {skills_to_add[0]}" if skills_to_add else ""
    tailored_pitch = (
        f"{candidate_level} candidate with hands-on experience in {strength_snippet}, "
        f"ready to deliver impact as a {role.title}{gap_note}."
    )

    return {
        "title": role.title,
        "category": role.category,
        "match_percent": match_percent,
        "readiness_tier": readiness,
        "market_demand": role.market_demand,
        "seniority": role.typical_level,
        "why_it_fits": why,
        "tailored_pitch": tailored_pitch,
        "role_summary": role.summary,
        "interview_focus": list(role.interview_focus),
        "matched_skills": matched_skills[:8],
        "skills_to_add": skills_to_add,
        "search_links": _build_job_links(role.title),
    }


def _build_career_roadmap(
    top_jobs: list[dict[str, Any]],
    quantified_count: int,
    missing_keywords: list[str],
) -> list[dict[str, Any]]:
    """Build a concrete 3-step roadmap to elevate ATS score and unlock top roles."""
    roadmap: list[dict[str, Any]] = []
    top_role_title = top_jobs[0]["title"] if top_jobs else "your target role"

    if quantified_count < 3:
        roadmap.append(
            {
                "step": 1,
                "title": "Quantify 3+ key engineering/business outcomes",
                "impact": "+10–14 ATS points",
                "detail": "Add percentages, latency gains, revenue/cost impact, or user scale to your recent bullets.",
            }
        )
    else:
        roadmap.append(
            {
                "step": 1,
                "title": f"Tailor top summary directly to {top_role_title}",
                "impact": "+6–8 recruiter relevance",
                "detail": "Mirror the exact title and top 3 core stack tools in your opening 2-line profile.",
            }
        )

    gap_skills = []
    for job in top_jobs[:3]:
        for s in job.get("skills_to_add", []):
            if s not in gap_skills:
                gap_skills.append(s)
    if missing_keywords:
        for kw in missing_keywords:
            if kw not in gap_skills:
                gap_skills.append(kw)

    focus_skills = ", ".join(gap_skills[:2]) if gap_skills else "system design & automated testing"
    roadmap.append(
        {
            "step": 2,
            "title": f"Bridge high-leverage skill gaps ({focus_skills})",
            "impact": "+8–12% job match",
            "detail": f"Build and ship one small deployed project or feature using {focus_skills} and link the GitHub repo.",
        }
    )

    roadmap.append(
        {
            "step": 3,
            "title": f"Prepare targeted interview stories for {top_role_title}",
            "impact": "Interview-ready",
            "detail": "Prepare 2 STAR stories showing architecture tradeoffs, debugging ownership, and measurable results.",
        }
    )
    return roadmap


def analyze_locally(
    resume_text: str,
    target_role: str = "",
    job_description: str = "",
) -> dict[str, Any]:
    """Perform comprehensive local ATS, writing, and job-fit analysis without an external API key."""
    words = resume_text.split()
    word_count = len(words)
    lower_text = resume_text.lower()
    contact = _extract_contact_signals(resume_text)
    sections = _detect_sections(resume_text)
    skills = detect_skills(resume_text)
    skill_set = set(skills)
    bullets = _extract_bullets_and_lines(resume_text)
    level = _estimate_experience_level(resume_text)

    # 1. Contact & Links Score (0-100)
    contact_score = 20
    if contact["email"]:
        contact_score += 30
    if contact["phone"]:
        contact_score += 20
    if contact["linkedin"]:
        contact_score += 15
    if contact["portfolio"]:
        contact_score += 15

    # 2. Structure & Sections Score (0-100)
    core_sections = ["Experience", "Education", "Skills"]
    present_core = sum(1 for sec in core_sections if sections.get(sec))
    optional_present = sum(
        1 for sec in ("Summary / Objective", "Projects", "Certifications") if sections.get(sec)
    )
    structure_score = min(
        100,
        int((present_core / 3) * 65 + (optional_present / 3) * 20 + (15 if 220 <= word_count <= 950 else 5)),
    )

    # 3. Impact & Metrics Score (0-100)
    quantified_lines = [b for b in bullets if _has_quantified_metric(b)]
    quant_ratio = len(quantified_lines) / max(len(bullets), 1)
    impact_score = min(100, int(25 + min(quant_ratio * 150, 75)))

    # 4. Action Verbs, Cliches & Clarity Score (0-100)
    strong_count = 0
    weak_count = 0
    starting_verbs: list[str] = []
    for b in bullets:
        lower = b.lower()
        first_word = re.sub(r"[^a-z]", "", lower.split()[0]) if lower.split() else ""
        if first_word:
            starting_verbs.append(first_word)
        if first_word in STRONG_VERBS:
            strong_count += 1
        if any(phrase in lower for phrase in WEAK_PHRASES):
            weak_count += 1

    cliches_detected = [phrase for phrase in CLICHE_PHRASES if phrase in lower_text]
    verb_counts = Counter(v for v in starting_verbs if len(v) > 2)
    repeated_verbs = [verb for verb, cnt in verb_counts.items() if cnt >= 3]

    strong_ratio = strong_count / max(len(bullets), 1)
    clarity_score = max(
        25,
        min(100, int(45 + strong_ratio * 55 - weak_count * 8 - len(cliches_detected) * 5)),
    )

    # 5. Skills & Keywords Score (0-100)
    jd_missing = _extract_jd_keywords(job_description, resume_text)
    skill_depth = min(100, 25 + len(skills) * 7)
    if job_description.strip() and jd_missing:
        skill_depth = max(30, skill_depth - min(25, len(jd_missing) * 3))

    overall_score = int(
        round(
            contact_score * 0.15
            + structure_score * 0.22
            + impact_score * 0.25
            + clarity_score * 0.18
            + skill_depth * 0.20
        )
    )

    if overall_score >= 82:
        ats_verdict = "Strong"
    elif overall_score >= 66:
        ats_verdict = "Competitive"
    elif overall_score >= 50:
        ats_verdict = "Needs Work"
    else:
        ats_verdict = "Critical Revisions Needed"

    # Section checklist
    section_checklist = [
        {
            "section": "Contact Info & Links",
            "present": contact["email"] and contact["phone"],
            "status": "good" if (contact["email"] and contact["phone"] and (contact["linkedin"] or contact["portfolio"])) else ("warn" if contact["email"] else "missing"),
            "note": (
                "Email, phone, and profile links detected."
                if contact["email"] and contact["phone"] and (contact["linkedin"] or contact["portfolio"])
                else "Ensure email, phone, LinkedIn, and GitHub/portfolio URLs are clearly listed at the top."
            ),
        }
    ]
    for sec_name, present in sections.items():
        status = "good" if present else ("missing" if sec_name in core_sections else "warn")
        note = (
            f"'{sec_name}' heading detected."
            if present
            else (
                f"Add a clear '{sec_name}' section so ATS parsers index your background accurately."
                if sec_name in core_sections
                else f"Consider adding a '{sec_name}' section if applicable to strengthen your profile."
            )
        )
        section_checklist.append({"section": sec_name, "present": present, "status": status, "note": note})

    # Strongest Signals & Red Flags
    strongest_signals: list[str] = []
    if len(quantified_lines) >= 2:
        strongest_signals.append(f"{len(quantified_lines)} quantified achievement(s) with measurable numbers")
    if len(skills) >= 8:
        strongest_signals.append(f"Broad technical/domain stack ({len(skills)} recognized skills)")
    if contact["linkedin"] and contact["portfolio"]:
        strongest_signals.append("Both LinkedIn and GitHub/portfolio links included")
    if sections.get("Projects"):
        strongest_signals.append("Dedicated Projects section proves hands-on building")
    if not strongest_signals:
        strongest_signals.append("Clear baseline career history ready for metric amplification")

    red_flags: list[str] = []
    if weak_count > 0:
        red_flags.append(f"{weak_count} passive bullet(s) ('worked on' / 'responsible for')")
    if len(quantified_lines) < 2:
        red_flags.append("Very few measurable metrics (%, $, latency, or scale)")
    if cliches_detected:
        red_flags.append(f"Generic buzzwords detected: {', '.join(cliches_detected[:3])}")
    if repeated_verbs:
        red_flags.append(f"Repeated starting verb(s): {', '.join(repeated_verbs[:3])}")

    # Actionable Improvements
    improvements: list[dict[str, str]] = []
    if len(quantified_lines) < 3:
        improvements.append(
            {
                "priority": "high",
                "category": "Impact",
                "title": "Add measurable numbers and outcomes",
                "issue": f"Only {len(quantified_lines)} bullet(s) include metrics (%, $, latency, user scale, or time saved).",
                "recommendation": "Quantify at least 3–5 achievements using 'Action Verb + Task + Measurable Result' (e.g., 'Reduced API latency by 38% for 50K monthly users').",
            }
        )
    if weak_count > 0:
        improvements.append(
            {
                "priority": "high",
                "category": "Clarity",
                "title": "Replace passive responsibility phrases",
                "issue": f"Detected {weak_count} line(s) using passive wording like 'responsible for', 'worked on', or 'helped with'.",
                "recommendation": "Start every experience bullet with a high-impact action verb (Architected, Built, Automated, Led, Optimized).",
            }
        )
    if cliches_detected:
        improvements.append(
            {
                "priority": "medium",
                "category": "Clarity",
                "title": "Remove unsupported buzzwords and clichés",
                "issue": f"Found subjective buzzwords ({', '.join(cliches_detected[:4])}) that recruiters ignore without evidence.",
                "recommendation": "Replace self-descriptions with concrete proof—projects shipped, metrics improved, or teams mentored.",
            }
        )
    if repeated_verbs:
        improvements.append(
            {
                "priority": "low",
                "category": "Style",
                "title": "Vary repetitive opening action verbs",
                "issue": f"Multiple bullets begin with the same verb ({', '.join(repeated_verbs)}).",
                "recommendation": "Mix leadership and execution verbs (e.g., Spearheaded, Automated, Scaled, Refactored, Delivered).",
            }
        )
    if not contact["linkedin"] or not contact["portfolio"]:
        improvements.append(
            {
                "priority": "medium",
                "category": "ATS",
                "title": "Include clickable LinkedIn and GitHub/Portfolio links",
                "issue": "Missing LinkedIn and/or GitHub/portfolio URL in the header.",
                "recommendation": "Add full URLs for LinkedIn and GitHub/portfolio so recruiters can verify projects in one click.",
            }
        )
    if not sections["Summary / Objective"]:
        improvements.append(
            {
                "priority": "medium",
                "category": "Structure",
                "title": "Add a tailored 2–3 line Professional Summary",
                "issue": "No Summary/Profile section was detected at the top of the resume.",
                "recommendation": "Write a concise headline summary highlighting your target role, years of experience, top 3 skills, and biggest achievement.",
            }
        )
    if not sections["Skills"]:
        improvements.append(
            {
                "priority": "high",
                "category": "Structure",
                "title": "Create a dedicated Technical/Core Skills section",
                "issue": "ATS parsers rely heavily on a structured Skills block to match keywords.",
                "recommendation": "Group your skills into clear categories (e.g., Languages, Frameworks, Cloud/DevOps, Data/Tools).",
            }
        )
    if word_count < 200:
        improvements.append(
            {
                "priority": "high",
                "category": "Content",
                "title": "Expand thin resume content",
                "issue": f"Your resume has only {word_count} words, which may lack enough detail for recruiters and ATS ranking.",
                "recommendation": "Target 350–700 words for a 1-page resume by expanding project architecture, tools used, and outcomes.",
            }
        )
    elif word_count > 1050:
        improvements.append(
            {
                "priority": "medium",
                "category": "Clarity",
                "title": "Tighten resume length for faster scanning",
                "issue": f"Your resume is {word_count} words long, which risks burying your strongest accomplishments.",
                "recommendation": "Trim older or repetitive bullets and keep each bullet to 1–2 crisp lines.",
            }
        )
    if jd_missing:
        improvements.append(
            {
                "priority": "high",
                "category": "Skills",
                "title": "Close keyword gaps against your target job description",
                "issue": f"Missing {len(jd_missing)} key terms found in the job description.",
                "recommendation": f"Naturally weave applicable keywords ({', '.join(jd_missing[:5])}) into your Skills and Experience bullets if you have worked with them.",
            }
        )

    # Suitable Jobs Ranking (top 8 roles so users can explore & filter by readiness)
    job_matches = sorted(
        (_score_job_match(role, skill_set, target_role, level) for role in JOB_ROLES),
        key=lambda j: j["match_percent"],
        reverse=True,
    )
    top_jobs = job_matches[:8]

    missing_keywords = jd_missing
    if not missing_keywords and top_jobs:
        gap_pool: list[str] = []
        for job in top_jobs[:2]:
            for gap in job["skills_to_add"]:
                if gap not in gap_pool:
                    gap_pool.append(gap)
        missing_keywords = gap_pool[:8]

    top_skill_str = ", ".join(skills[:5]) if skills else "general professional skills"
    candidate_summary = (
        f"Detected an {level} profile ({word_count} words) with key strengths in {top_skill_str}. "
        f"Best immediate job alignment is with {top_jobs[0]['title']} ({top_jobs[0]['match_percent']}% match)."
    )

    quant_pct = int(round((len(quantified_lines) / max(len(bullets), 1)) * 100))

    return {
        "engine": "local",
        "overall_score": overall_score,
        "ats_verdict": ats_verdict,
        "candidate_summary": candidate_summary,
        "detected_level": level,
        "word_count": word_count,
        "detected_skills": skills,
        "strongest_signals": strongest_signals,
        "red_flags": red_flags,
        "cliches_detected": cliches_detected,
        "repeated_verbs": repeated_verbs,
        "readability_stats": {
            "bullet_count": len(bullets),
            "quantified_bullets": len(quantified_lines),
            "quantified_percent": quant_pct,
            "estimated_pages": max(1, round(word_count / 480)) if word_count > 550 else 1,
        },
        "dimension_scores": {
            "contact_and_links": contact_score,
            "structure_and_sections": structure_score,
            "impact_and_metrics": impact_score,
            "action_verbs_and_clarity": clarity_score,
            "skills_and_keywords": skill_depth,
        },
        "section_checklist": section_checklist,
        "improvements": improvements,
        "bullet_rewrites": _generate_bullet_rewrites(bullets),
        "missing_keywords": missing_keywords,
        "career_roadmap": _build_career_roadmap(top_jobs, len(quantified_lines), missing_keywords),
        "suitable_jobs": top_jobs,
    }


def _strip_json_fences(raw_text: str) -> str:
    """Remove accidental markdown code fences around JSON output."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


async def _call_gemini(
    api_key: str,
    user_prompt: str,
    system_prompt: str = RESUME_ANALYSIS_SYSTEM_PROMPT,
    json_mode: bool = True,
    model: str = "gemini-2.5-flash",
) -> str:
    """Call Google Gemini REST API and return text response."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    gen_config: dict[str, Any] = {"temperature": 0.25}
    if json_mode:
        gen_config["responseMimeType"] = "application/json"

    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": gen_config,
    }
    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()

    return data["candidates"][0]["content"]["parts"][0]["text"]


async def _call_openai(
    api_key: str,
    user_prompt: str,
    system_prompt: str = RESUME_ANALYSIS_SYSTEM_PROMPT,
    json_mode: bool = True,
    model: str = "gpt-4o-mini",
) -> str:
    """Call OpenAI Chat Completions API and return text response."""
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.25,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=45.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()

    return data["choices"][0]["message"]["content"]


def _merge_llm_with_baseline(llm_data: dict[str, Any], baseline: dict[str, Any], engine_name: str) -> dict[str, Any]:
    """Ensure LLM output always contains every expected UI field and job search links."""
    merged = dict(baseline)
    for key in (
        "overall_score",
        "ats_verdict",
        "candidate_summary",
        "detected_level",
        "detected_skills",
        "strongest_signals",
        "red_flags",
        "cliches_detected",
        "dimension_scores",
        "section_checklist",
        "improvements",
        "bullet_rewrites",
        "missing_keywords",
        "career_roadmap",
    ):
        if llm_data.get(key) is not None:
            merged[key] = llm_data[key]

    llm_jobs = llm_data.get("suitable_jobs")
    if isinstance(llm_jobs, list) and llm_jobs:
        enriched_jobs = []
        for job in llm_jobs[:8]:
            title = str(job.get("title", "Software Engineer"))
            pct = int(job.get("match_percent", 75))
            enriched_jobs.append(
                {
                    "title": title,
                    "category": job.get("category", "AI Recommended"),
                    "match_percent": pct,
                    "readiness_tier": job.get("readiness_tier", _readiness_tier(pct)),
                    "market_demand": job.get("market_demand", "High"),
                    "seniority": job.get("seniority", merged.get("detected_level", "Mid-Level")),
                    "why_it_fits": job.get("why_it_fits", ""),
                    "tailored_pitch": job.get("tailored_pitch", ""),
                    "role_summary": job.get("role_summary", ""),
                    "interview_focus": job.get("interview_focus", []),
                    "matched_skills": job.get("matched_skills", [])[:8],
                    "skills_to_add": job.get("skills_to_add", [])[:5],
                    "search_links": _build_job_links(title),
                }
            )
        merged["suitable_jobs"] = enriched_jobs

    merged["engine"] = engine_name
    return merged


def _resolve_keys(provider: str, api_key: str) -> tuple[str, str, str]:
    """Resolve provider choice and Gemini/OpenAI keys."""
    chosen = (provider or "auto").lower().strip()
    gemini_key = api_key.strip() if chosen == "gemini" and api_key.strip() else os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = api_key.strip() if chosen == "openai" and api_key.strip() else os.getenv("OPENAI_API_KEY", "").strip()

    if chosen == "auto" and api_key.strip():
        if api_key.strip().startswith("AIza"):
            gemini_key = api_key.strip()
        else:
            openai_key = api_key.strip()
    return chosen, gemini_key, openai_key


async def analyze_resume(
    resume_text: str,
    target_role: str = "",
    job_description: str = "",
    provider: str = "auto",
    api_key: str = "",
) -> dict[str, Any]:
    """Analyze a resume using an LLM provider when configured, or the built-in analyzer."""
    baseline = analyze_locally(resume_text, target_role=target_role, job_description=job_description)
    prompt = build_resume_analysis_prompt(resume_text, target_role=target_role, job_description=job_description)
    chosen_provider, gemini_key, openai_key = _resolve_keys(provider, api_key)

    if chosen_provider == "local":
        return baseline

    try:
        if chosen_provider in ("gemini", "auto") and gemini_key:
            raw = await _call_gemini(gemini_key, prompt)
            llm_result = json.loads(_strip_json_fences(raw))
            return _merge_llm_with_baseline(llm_result, baseline, engine_name="gemini")
        if chosen_provider in ("openai", "auto") and openai_key:
            raw = await _call_openai(openai_key, prompt)
            llm_result = json.loads(_strip_json_fences(raw))
            return _merge_llm_with_baseline(llm_result, baseline, engine_name="openai")
    except Exception as exc:
        baseline["engine"] = "local (LLM fallback)"
        baseline["engine_note"] = f"External AI call fell back to local analyzer: {exc}"
        return baseline

    return baseline


def _local_coach_reply(resume_text: str, question: str, target_role: str = "") -> str:
    """Generate a tailored career-coach answer grounded in the candidate's actual resume."""
    analysis = analyze_locally(resume_text, target_role=target_role)
    q = question.lower()
    skills = analysis["detected_skills"]
    top_jobs = analysis["suitable_jobs"]
    top_role = target_role.strip() or (top_jobs[0]["title"] if top_jobs else "Software / AI Engineer")
    top_skills_str = ", ".join(skills[:4]) if skills else "your core technical tools"
    top_gaps = top_jobs[0]["skills_to_add"] if top_jobs else analysis["missing_keywords"][:3]

    if "headline" in q or "linkedin" in q or "summary" in q:
        return (
            f"Recommended LinkedIn Headline & Summary for {top_role}:\n\n"
            f"• Headline: {top_role} | {' • '.join(skills[:4]) if skills else 'Problem Solver & Builder'}\n"
            f"• 2-Line About Pitch: {analysis['detected_level']} builder specializing in {top_skills_str}. "
            f"Focused on shipping reliable systems with measurable performance and business impact.\n"
            f"• Tip: Pin your strongest GitHub project link directly in your Featured section."
        )

    if "85" in q or "score" in q or "ats" in q or "improve" in q:
        top_fixes = analysis["improvements"][:3]
        lines = [f"To push your current ATS score ({analysis['overall_score']}/100) above 85+:"]
        for i, item in enumerate(top_fixes, start=1):
            lines.append(f"{i}. {item['title']} — {item['recommendation']}")
        if analysis["bullet_rewrites"]:
            lines.append(f"\nQuick win rewrite:\n→ {analysis['bullet_rewrites'][0]['improved']}")
        return "\n".join(lines)

    if "message" in q or "recruiter" in q or "cold" in q or "email" in q or "pitch" in q:
        pitch = top_jobs[0]["tailored_pitch"] if top_jobs else f"Experienced with {top_skills_str}."
        return (
            f"Ready-to-send Recruiter Outreach Note for {top_role}:\n\n"
            f"\"Hi [Name], I noticed your team is hiring for a {top_role}. {pitch} "
            f"I'd love to share how my work with {top_skills_str} can help your team ship faster — open to a quick 10-minute chat?\""
        )

    if "skill" in q or "learn" in q or "gap" in q or "next" in q:
        gap_str = ", ".join(top_gaps[:3]) if top_gaps else "System Design, CI/CD, and Cloud Deployment"
        return (
            f"Highest-ROI Skills to Add Next for {top_role}:\n\n"
            f"• Priority gaps detected: {gap_str}\n"
            f"• Why: Adding {top_gaps[0] if top_gaps else 'these skills'} alongside {top_skills_str} directly boosts your match on {top_role} ({top_jobs[0]['match_percent']}% → 90%+).\n"
            f"• Action: Build one small end-to-end project using {top_gaps[0] if top_gaps else 'cloud CI/CD'} and add 1 quantified bullet for it."
        )

    if "interview" in q or "prepare" in q:
        focus = top_jobs[0].get("interview_focus", []) if top_jobs else []
        focus_str = "\n".join(f"• {topic}" for topic in focus) if focus else "• Core system design & project deep-dives"
        return (
            f"Interview Prep Focus for {top_role} ({top_jobs[0]['match_percent']}% match):\n\n"
            f"{focus_str}\n"
            f"• Be ready to walk through your strongest {skills[0] if skills else 'technical'} project, tradeoffs you made, and measurable results."
        )

    # General tailored guidance
    top_3_roles = ", ".join(f"{j['title']} ({j['match_percent']}%)" for j in top_jobs[:3])
    return (
        f"Career Strategy Snapshot (Score: {analysis['overall_score']}/100 • {analysis['detected_level']}):\n\n"
        f"• Top Matching Roles: {top_3_roles}\n"
        f"• Strongest Assets: {', '.join(analysis['strongest_signals'][:2])}\n"
        f"• Top Next Step: {analysis['career_roadmap'][0]['title']} ({analysis['career_roadmap'][0]['impact']})"
    )


async def ask_career_coach(
    resume_text: str,
    question: str,
    target_role: str = "",
    provider: str = "auto",
    api_key: str = "",
) -> dict[str, str]:
    """Answer a personalized career/resume question using LLM if available or local coach."""
    chosen_provider, gemini_key, openai_key = _resolve_keys(provider, api_key)
    prompt = build_coach_prompt(resume_text=resume_text, question=question, target_role=target_role)

    if chosen_provider != "local":
        try:
            if chosen_provider in ("gemini", "auto") and gemini_key:
                answer = await _call_gemini(
                    gemini_key,
                    prompt,
                    system_prompt=CAREER_COACH_SYSTEM_PROMPT,
                    json_mode=False,
                )
                return {"answer": answer.strip(), "engine": "gemini"}
            if chosen_provider in ("openai", "auto") and openai_key:
                answer = await _call_openai(
                    openai_key,
                    prompt,
                    system_prompt=CAREER_COACH_SYSTEM_PROMPT,
                    json_mode=False,
                )
                return {"answer": answer.strip(), "engine": "openai"}
        except Exception:
            pass

    return {
        "answer": _local_coach_reply(resume_text, question, target_role=target_role),
        "engine": "local",
    }
