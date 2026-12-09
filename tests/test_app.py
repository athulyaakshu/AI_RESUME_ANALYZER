"""Automated tests for parser, analyzer, AI coach, and FastAPI endpoints."""

from __future__ import annotations

import io
from docx import Document
from fastapi.testclient import TestClient

from app.analyzer import analyze_locally, detect_skills
from app.main import SAMPLE_RESUME_TEXT, app
from app.parser import ResumeParseError, extract_resume_text


client = TestClient(app)


def test_detect_skills_avoids_false_positives() -> None:
    text = "I have good communication skills and worked on project documentation."
    skills = detect_skills(text)
    assert "Go" not in skills
    assert "JavaScript" not in skills


def test_local_analysis_flags_improvements_cliches_and_matches_jobs() -> None:
    weak_resume = """
    Jane Doe
    jane@example.com
    SUMMARY
    Hardworking team player and self-starter looking for opportunities.
    EXPERIENCE
    - Worked on backend services and helped with SQL queries.
    - Responsible for building Python scripts.
    SKILLS
    Python, SQL, FastAPI, Docker, Git
    EDUCATION
    B.S. Computer Science
    """
    result = analyze_locally(weak_resume, target_role="Backend Software Engineer")
    assert 0 <= result["overall_score"] <= 100
    assert len(result["improvements"]) >= 2
    assert len(result["bullet_rewrites"]) >= 1
    assert "hardworking" in result["cliches_detected"]
    assert len(result["career_roadmap"]) == 3
    assert len(result["suitable_jobs"]) >= 5
    top_job = result["suitable_jobs"][0]
    assert "readiness_tier" in top_job
    assert "tailored_pitch" in top_job
    top_titles = [j["title"] for j in result["suitable_jobs"]]
    assert "Backend Software Engineer" in top_titles


def test_docx_upload_parsing_and_analyze_endpoint() -> None:
    doc = Document()
    for line in SAMPLE_RESUME_TEXT.splitlines():
        if line.strip():
            doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)

    resp = client.post(
        "/api/analyze",
        files={"file": ("sample_resume.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        data={"target_role": "AI / Machine Learning Engineer", "provider": "local"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["source"] == "sample_resume.docx"
    assert payload["overall_score"] >= 60
    assert payload["extracted_text"]
    assert payload["strongest_signals"]
    assert any("AI / Machine Learning Engineer" == j["title"] for j in payload["suitable_jobs"])


def test_jd_missing_keywords_detected() -> None:
    resp = client.post(
        "/api/analyze",
        data={
            "resume_text": SAMPLE_RESUME_TEXT,
            "job_description": "Looking for Kubernetes, Terraform, GraphQL, and Apache Spark experience.",
            "provider": "local",
        },
    )
    assert resp.status_code == 200
    missing = resp.json()["missing_keywords"]
    assert any("Kubernetes" in kw for kw in missing)


def test_ai_coach_endpoint_answers_tailored_questions() -> None:
    resp = client.post(
        "/api/coach",
        json={
            "resume_text": SAMPLE_RESUME_TEXT,
            "question": "Write a LinkedIn headline for me",
            "target_role": "AI / Machine Learning Engineer",
            "provider": "local",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["engine"] == "local"
    assert "AI / Machine Learning Engineer" in data["answer"]


def test_prompts_and_sample_endpoints() -> None:
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"
    prompts = client.get("/api/prompts").json()
    assert "system_prompt" in prompts
    assert "career_roadmap" in prompts["system_prompt"]
    sample = client.get("/api/sample-resume").json()
    assert "Python" in sample["resume_text"]


def test_rejects_short_or_unsupported_input() -> None:
    try:
        extract_resume_text(pasted_text="too short")
        assert False, "Expected ResumeParseError"
    except ResumeParseError:
        pass

    resp = client.post("/api/analyze", data={"resume_text": "hi"})
    assert resp.status_code == 400
