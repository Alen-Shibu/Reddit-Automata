import re
from pathlib import Path

import pymupdf


KNOWN_SKILLS = {
    "python", "java", "javascript", "typescript", "react", "next.js", "node.js", "express",
    "mongodb", "postgresql", "mysql", "sqlite", "fastapi", "django", "flask", "html", "css",
    "tailwind", "git", "github", "docker", "aws", "azure", "c++", "c#", ".net", "php",
    "laravel", "vue", "angular", "spring", "rest api", "graphql", "linux", "machine learning",
    "sql", "data analysis", "pandas", "numpy", "figma", "flutter", "kotlin", "swift", "redis",
}


def read_pdf(path: str | Path) -> str:
    document = pymupdf.open(path)
    try:
        pages = [page.get_text("text") for page in document]
        text = "\n".join(pages).strip()
    finally:
        document.close()
    if not text:
        raise ValueError("The PDF has no selectable text. OCR is not included in this simple first version.")
    return text


def make_profile(text: str) -> dict:
    lower = text.lower()
    skills = sorted(skill for skill in KNOWN_SKILLS if re.search(rf"(?<!\w){re.escape(skill)}(?!\w)", lower))
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {
        "skills": skills,
        "projects": _section(lines, ("projects", "project experience")),
        "education": _section(lines, ("education", "academic")),
        "experience": _section(lines, ("experience", "employment", "internship")),
        "achievements": _section(lines, ("achievements", "certifications", "awards")),
        "summary": "\n".join(lines[:80])[:5000],
    }


def _section(lines: list[str], headings: tuple[str, ...]) -> list[str]:
    start = None
    for index, line in enumerate(lines):
        if any(line.lower().strip(" :") == heading for heading in headings):
            start = index + 1
            break
    if start is None:
        return []
    result = []
    for line in lines[start:]:
        if line.isupper() and len(line) < 50:
            break
        result.append(line)
        if len(result) == 12:
            break
    return result

