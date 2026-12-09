"""FastAPI web server for the AI Resume Analyzer."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.analyzer import analyze_resume, ask_career_coach
from app.parser import ResumeParseError, extract_resume_text
from app.prompts import RESUME_ANALYSIS_SYSTEM_PROMPT, build_resume_analysis_prompt

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

SAMPLE_RESUME_TEXT = """Aarav Sharma
aarav.sharma@email.com | +91-9876543210 | linkedin.com/in/aaravsharma | github.com/aaravsharma

PROFESSIONAL SUMMARY
Computer Science graduate with 1+ year of experience building web backends, REST APIs, and machine learning prototypes in Python and JavaScript.

TECHNICAL SKILLS
Languages: Python, JavaScript, SQL, HTML, CSS
Frameworks & Libraries: FastAPI, Flask, React, Pandas, Scikit-Learn, PyTorch
Tools & Cloud: Git, Docker, AWS, PostgreSQL, Linux

EXPERIENCE
Junior Software Developer — NovaTech Labs (2025 – Present)
- Worked on backend APIs in Python and FastAPI for internal customer dashboards.
- Responsible for writing SQL queries and optimizing database reports.
- Built a customer churn prediction prototype using Scikit-Learn, improving retention outreach by 18%.
- Collaborated with frontend developers using React and Git in agile sprints.

Software Engineering Intern — CloudWave Solutions (Summer 2024)
- Helped with containerizing microservices using Docker and deploying test builds on AWS.
- Created automated pytest checks for 12 API endpoints.

PROJECTS
AI Resume Screener & Matcher
- Developed an NLP keyword extraction service using Python and FastAPI.
- Integrated PDF text parsing and ranked candidate fit across 10 engineering roles.

EDUCATION
B.Tech in Computer Science & Engineering — State Institute of Technology (2020 – 2024)
"""

app = FastAPI(title="AI Resume Analyzer", version="2.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class CoachRequest(BaseModel):
    resume_text: str
    question: str
    target_role: str = ""
    provider: str = "auto"
    api_key: str = ""


@app.get("/")
async def index() -> FileResponse:
    """Serve the main AI Resume Analyzer web application."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict[str, object]:
    """Return server status and whether environment AI keys are configured."""
    return {
        "status": "ok",
        "gemini_env_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
        "openai_env_configured": bool(os.getenv("OPENAI_API_KEY", "").strip()),
    }


@app.get("/api/prompts")
async def get_prompts() -> dict[str, str]:
    """Return the system and sample user prompts used for AI resume evaluation."""
    return {
        "system_prompt": RESUME_ANALYSIS_SYSTEM_PROMPT,
        "user_prompt_template": build_resume_analysis_prompt(
            resume_text="{{RESUME_TEXT}}",
            target_role="{{TARGET_ROLE}}",
            job_description="{{JOB_DESCRIPTION}}",
        ),
    }


@app.get("/api/sample-resume")
async def get_sample_resume() -> dict[str, str]:
    """Return a realistic sample resume for one-click testing."""
    return {
        "resume_text": SAMPLE_RESUME_TEXT,
        "target_role": "AI / Machine Learning Engineer",
    }


@app.post("/api/analyze")
async def analyze_endpoint(
    file: UploadFile | None = File(default=None),
    resume_text: str = Form(default=""),
    target_role: str = Form(default=""),
    job_description: str = Form(default=""),
    provider: str = Form(default="auto"),
    api_key: str = Form(default=""),
) -> dict[str, object]:
    """Parse an uploaded or pasted resume and return improvements and suitable jobs."""
    file_bytes: bytes | None = None
    filename: str | None = None
    if file is not None and file.filename:
        filename = file.filename
        file_bytes = await file.read()

    try:
        extracted_text, source_label = extract_resume_text(
            filename=filename,
            file_bytes=file_bytes,
            pasted_text=resume_text,
        )
    except ResumeParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = await analyze_resume(
        resume_text=extracted_text,
        target_role=target_role,
        job_description=job_description,
        provider=provider,
        api_key=api_key,
    )
    result["source"] = source_label
    result["extracted_text"] = extracted_text
    result["extracted_preview"] = extracted_text[:600]
    return result


@app.post("/api/coach")
async def coach_endpoint(payload: CoachRequest) -> dict[str, str]:
    """Answer personalized follow-up questions about the analyzed resume."""
    if not payload.resume_text.strip() or not payload.question.strip():
        raise HTTPException(status_code=400, detail="Both resume_text and question are required.")

    return await ask_career_coach(
        resume_text=payload.resume_text,
        question=payload.question,
        target_role=payload.target_role,
        provider=payload.provider,
        api_key=payload.api_key,
    )
