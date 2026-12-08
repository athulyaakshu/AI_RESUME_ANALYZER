# AI Resume Analyzer

A full-stack web application that parses resumes (`.pdf`, `.docx`, `.txt`, `.md`, or pasted text), checks ATS readiness and writing quality, recommends specific improvements with before/after bullet rewrites, and matches candidates to suitable job roles.

## Quick Start

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open [http://127.0.0.1:8000](http://127.0.0.1:8000) in your browser.

## Optional LLM Mode
Works out of the box with zero API keys using the built-in analyzer. To enable Gemini or OpenAI analysis, either enter an API key in **AI Engine Settings** on the website or set `GEMINI_API_KEY` / `OPENAI_API_KEY` before starting the server.

## Run Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
