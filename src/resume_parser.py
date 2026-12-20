import os
import re
from pathlib import Path

class ResumeParser:
    """Parses resumes to extract information to be used as filters."""
    def __init__(self, resume_path: str):
        self.resume_path = Path(resume_path)

    def extract_skills(self, configured_skills: list[str]) -> list[str]:
        """Matches resume content against a list of skills."""
        if not self.resume_path.exists():
            return []

        # For a truly robust parser, we'd use pdfplumber or python-docx
        # For now, we handle basic text-based files as a placeholder
        try:
            # Try to read as text first
            content = self.resume_path.read_text(encoding='utf-8', errors='ignore').lower()
        except Exception:
            return []

        found = []
        for skill in configured_skills:
            pattern = r"\b" + re.escape(skill.lower()) + r"\b"
            if re.search(pattern, content):
                found.append(skill)
        return found

    def estimate_experience_months(self) -> int:
        """
        Estimates total experience from resume content.
        Placeholder implementation: returns a default or searches for years of experience.
        """
        if not self.resume_path.exists():
            return 0

        try:
            content = self.resume_path.read_text(encoding='utf-8', errors='ignore').lower()
            # Match "X years of experience", "for X years", etc.
            matches = re.findall(r"(\d+)\+?\s*years?\s+(?:of\s+)?experience", content)
            if not matches:
                matches = re.findall(r"(?:for|with)\s+(\d+)\+?\s*years", content)
            if matches:
                years = max(int(m) for m in matches)
                return years * 12
        except Exception:
            pass

        return 0
