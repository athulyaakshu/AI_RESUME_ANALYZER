"""Resume document parsing utilities for PDF, DOCX, and plain text."""

from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_RESUME_BYTES = 8 * 1024 * 1024  # 8 MB


class ResumeParseError(ValueError):
    """Raised when a resume file cannot be parsed or contains no readable text."""


def normalize_text(raw: str) -> str:
    """Clean control characters and excessive blank lines while preserving line structure."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    cleaned_lines: list[str] = []
    blank_streak = 0
    for line in lines:
        if not line:
            blank_streak += 1
            if blank_streak <= 1:
                cleaned_lines.append("")
        else:
            blank_streak = 0
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def extract_text_from_pdf(data: bytes) -> str:
    """Extract text across all pages of a PDF byte stream."""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ResumeParseError(f"Could not read PDF file: {exc}") from exc

    pages: list[str] = []
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            page_text = ""
        if page_text.strip():
            pages.append(page_text)

    combined = normalize_text("\n\n".join(pages))
    if not combined:
        raise ResumeParseError(
            "No selectable text was found in this PDF. It may be a scanned image; "
            "please upload a text-based PDF, DOCX, or paste the resume text directly."
        )
    return combined


def extract_text_from_docx(data: bytes) -> str:
    """Extract paragraph and table text from a DOCX byte stream."""
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise ResumeParseError(f"Could not read DOCX file: {exc}") from exc

    parts: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    combined = normalize_text("\n".join(parts))
    if not combined:
        raise ResumeParseError("The uploaded DOCX file appears to be empty.")
    return combined


def extract_resume_text(
    filename: str | None = None,
    file_bytes: bytes | None = None,
    pasted_text: str | None = None,
) -> tuple[str, str]:
    """Extract normalized resume text from either an uploaded file or pasted text.

    Returns (normalized_text, source_label).
    """
    if file_bytes is not None and len(file_bytes) > 0:
        if len(file_bytes) > MAX_RESUME_BYTES:
            raise ResumeParseError("File exceeds the 8 MB upload limit.")
        ext = Path(filename or "resume.txt").suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise ResumeParseError(
                f"Unsupported file type '{ext or 'unknown'}'. Please upload PDF, DOCX, TXT, or MD."
            )
        if ext == ".pdf":
            return extract_text_from_pdf(file_bytes), filename or "uploaded.pdf"
        if ext == ".docx":
            return extract_text_from_docx(file_bytes), filename or "uploaded.docx"

        try:
            decoded = file_bytes.decode("utf-8")
        except UnicodeDecodeError:
            decoded = file_bytes.decode("latin-1", errors="ignore")
        cleaned = normalize_text(decoded)
        if not cleaned:
            raise ResumeParseError("The uploaded text file is empty.")
        return cleaned, filename or "uploaded.txt"

    if pasted_text and pasted_text.strip():
        cleaned = normalize_text(pasted_text)
        if len(cleaned) < 40:
            raise ResumeParseError(
                "Resume text is too short to analyze reliably (please provide at least 40 characters)."
            )
        return cleaned, "Pasted Text"

    raise ResumeParseError("Please upload a resume file (PDF/DOCX/TXT) or paste your resume text.")
