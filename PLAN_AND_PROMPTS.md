# AI Resume Analyzer — Project Plan & AI Prompts

## 1. Architecture & Implementation Plan

### Goal
Build a fast, reliable **AI Resume Analyzer** web application that accepts a resume (PDF, DOCX, TXT, or pasted text), evaluates its ATS compatibility and content quality, tells the user exactly what needs to be improved, and recommends suitable job roles with match scores, skill gaps, and direct job-search links.

### Tech Stack
- **Backend**: Python + FastAPI + Uvicorn
- **Document Parsing**: `pypdf` (PDF), `python-docx` (DOCX), plain UTF-8 text (TXT/paste)
- **Analysis Engine (Hybrid)**:
  1. **Built-in Smart Analyzer (Zero-API-Key Default)**: Heuristic + NLP-style rule engine that checks sections, contact details, action verbs, quantified metrics, bullet quality, keyword alignment, and matches against an 18+ role skill taxonomy. Works immediately offline or without paid API keys.
  2. **Optional LLM Mode (Gemini / OpenAI)**: Sends the structured prompt below to Gemini or an OpenAI-compatible API when an API key is supplied via environment variable (`GEMINI_API_KEY` / `OPENAI_API_KEY`) or in the web UI settings, with automatic fallback to the local analyzer if unreachable.
- **Frontend**: Responsive HTML5 + modern CSS + vanilla JavaScript served directly by FastAPI (no Node/build step required).

### Implementation Phases
1. **Environment & Dependencies**: Create Python `.venv` and install `fastapi`, `uvicorn`, `pypdf`, `python-docx`, `python-multipart`, `httpx`, `pytest`.
2. **Prompt Engineering (`app/prompts.py`)**: Define strict JSON-output system and user prompts for resume critique, bullet rewriting, keyword gap analysis, and job recommendations.
3. **Resume Parser (`app/parser.py`)**: Extract and normalize text from PDF, DOCX, TXT, and pasted content with helpful error messages for empty or image-only files.
4. **Job Taxonomy & Analyzer (`app/jobs_catalog.py`, `app/analyzer.py`)**:
   - Score 5 key dimensions: Contact & Links, Section Completeness, Impact & Quantification, Action Verbs & Clarity, and Skills & Keyword Depth.
   - Generate prioritized improvements (`high`, `medium`, `low`), weak-to-strong bullet rewrites, and missing keywords.
   - Rank suitable job roles with match %, matched skills, missing skills, fit explanation, and job-board links.
5. **API Server (`app/main.py`)**: Expose `/api/analyze`, `/api/prompts`, `/api/sample-resume`, `/api/health`, and serve static UI files.
6. **Frontend UI (`static/`)**: Drag-and-drop upload, text paste, optional target job description, score gauge, improvement checklist, bullet rewriter view, suitable jobs cards, and prompt viewer.
7. **Testing & Verification**: Automated `pytest` suite covering parser, analyzer scoring, job matching, and FastAPI endpoints, plus live browser verification.

---

## 2. Production AI Prompts

### System Prompt
```text
You are an expert Technical Recruiter, ATS (Applicant Tracking System) Specialist, and Career Coach.
Your task is to analyze a candidate's resume (and optional target role or job description) and return a strictly valid JSON object — with NO markdown code fences or extra commentary.

Evaluate the resume objectively on:
1. ATS Readiness & Structure (contact info, clear headings, parseable formatting, length).
2. Impact & Quantification (measurable results, metrics, %, $, scale, before/after outcomes).
3. Action Verbs & Writing Quality (strong leadership/execution verbs vs passive/vague phrasing).
4. Skills & Keyword Coverage (technical, domain, and soft skills relative to target roles).
5. Suitable Job Matching (3 to 6 realistic roles ordered by fit, with honest skill gaps).

Return JSON matching this exact schema:
{
  "overall_score": <integer 0-100>,
  "ats_verdict": "<Strong | Competitive | Needs Work | Critical Revisions Needed>",
  "candidate_summary": "<2-3 sentence summary of candidate profile, seniority, and core strengths>",
  "detected_level": "<Entry-Level / Junior | Mid-Level | Senior / Lead>",
  "detected_skills": ["skill1", "skill2"],
  "dimension_scores": {
    "contact_and_links": <0-100>,
    "structure_and_sections": <0-100>,
    "impact_and_metrics": <0-100>,
    "action_verbs_and_clarity": <0-100>,
    "skills_and_keywords": <0-100>
  },
  "section_checklist": [
    {"section": "Contact Info", "present": true, "status": "good|warn|missing", "note": "..."}
  ],
  "improvements": [
    {
      "priority": "high|medium|low",
      "category": "<Impact | ATS | Structure | Skills | Clarity>",
      "title": "<short actionable title>",
      "issue": "<what is wrong or missing>",
      "recommendation": "<concrete step to fix it>"
    }
  ],
  "bullet_rewrites": [
    {
      "original": "<weak bullet or line from resume>",
      "improved": "<stronger, quantified, action-oriented rewrite>",
      "reason": "<why this rewrite works better>"
    }
  ],
  "missing_keywords": ["keyword1", "keyword2"],
  "suitable_jobs": [
    {
      "title": "<job title>",
      "match_percent": <integer 0-100>,
      "seniority": "<level>",
      "why_it_fits": "<1-2 sentence explanation tied to resume evidence>",
      "matched_skills": ["skill1", "skill2"],
      "skills_to_add": ["gap1", "gap2"]
    }
  ]
}
```

### User Prompt Template
```text
Analyze the following resume and provide concrete improvements and suitable job recommendations.

Target Role (optional): {{TARGET_ROLE}}
Target Job Description (optional):
{{JOB_DESCRIPTION}}

Resume Text:
"""
{{RESUME_TEXT}}
"""
```
