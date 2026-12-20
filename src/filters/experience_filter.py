"""Experience range parsing and filtering."""
from __future__ import annotations

import re
from typing import Any

from src.sources.base import JobPosting


class ExperienceParser:
    """Parses experience requirements from job descriptions."""

    PATTERNS = [
        # "X+ years", "X years minimum"
        (r"(\d+)\s*\+\s*years?", lambda m: (float(m.group(1)), float(m.group(1)) + 10)),
        # "X - Y years", "X to Y years", "X-Y years"
        (r"(\d+)\s*[-–—]\s*(\d+)\s*years?", lambda m: (float(m.group(1)), float(m.group(2)))),
        (r"(\d+)\s*to\s*(\d+)\s*years?", lambda m: (float(m.group(1)), float(m.group(2)))),
        # "minimum X years", "at least X years"
        (r"minimum\s+(\d+)\s*years?", lambda m: (float(m.group(1)), float(m.group(1)) + 10)),
        (r"at least\s+(\d+)\s*years?", lambda m: (float(m.group(1)), float(m.group(1)) + 10)),
        # "X years experience", "X year"
        (r"(\d+)\s*years?\s*(?:of\s*)?experience", lambda m: (float(m.group(1)), float(m.group(1)) + 3)),
        (r"(\d+)\s*year", lambda m: (float(m.group(1)), float(m.group(1)) + 3)),
        # "entry level", "fresher", "0 years"
        (r"entry.?level", lambda m: (0.0, 2.0)),
        (r"fresher", lambda m: (0.0, 1.0)),
        (r"0\s*[-–—]\s*(\d+)\s*years?", lambda m: (0.0, float(m.group(1)))),
    ]

    DEFAULT_EXCLUDED_KEYWORDS = [
        "senior", "lead", "staff", "principal", "manager", "director",
        "head of", "vp", "vice president", "architect", "chief"
    ]

    @classmethod
    def parse_from_text(cls, text: str) -> tuple[float | None, float | None]:
        """Extract min/max years from text."""
        if not text:
            return None, None

        text_lower = text.lower()

        # Try patterns in order
        for pattern, extractor in cls.PATTERNS:
            match = re.search(pattern, text_lower)
            if match:
                return extractor(match)

        return None, None

    @classmethod
    def parse_from_job(cls, job: JobPosting) -> tuple[float | None, float | None]:
        """Parse experience from job posting (title + description)."""
        # First try structured fields
        if job.experience_min_years is not None and job.experience_max_years is not None:
            return job.experience_min_years, job.experience_max_years

        # Fall back to text parsing
        text = f"{job.title} {job.description}"
        return cls.parse_from_text(text)

    @classmethod
    def is_senior_role(cls, title: str, keywords: list[str] | None = None) -> bool:
        """Check if title contains one of the excluded seniority keywords."""
        if keywords is None:
            keywords = cls.DEFAULT_EXCLUDED_KEYWORDS
        title_lower = title.lower()
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw.lower())}\b", title_lower):
                return True
        return False


class ExperienceFilter:
    """Filters jobs by experience requirements."""

    def __init__(self, candidate_months: int, excluded_keywords: list[str] | None = None):
        self.candidate_months = candidate_months
        self.candidate_years = candidate_months / 12.0
        # An explicit empty list means "filter no titles", so only None falls back.
        if excluded_keywords is None:
            excluded_keywords = ExperienceParser.DEFAULT_EXCLUDED_KEYWORDS
        self.excluded_keywords = excluded_keywords

    def filter(self, jobs: list[JobPosting]) -> tuple[list[JobPosting], list[JobPosting]]:
        """
        Filter jobs by experience match.
        Returns (matching_jobs, rejected_jobs).
        """
        matching = []
        rejected = []

        for job in jobs:
            if self.matches(job):
                matching.append(job)
            else:
                rejected.append(job)

        return matching, rejected

    def matches(self, job: JobPosting) -> bool:
        """Check if job matches candidate experience."""
        # Check for excluded seniority in title
        if ExperienceParser.is_senior_role(job.title, self.excluded_keywords):
            return False

        # Parse experience from job
        min_years, max_years = ExperienceParser.parse_from_job(job)

        if min_years is None and max_years is None:
            # No experience info - include but could be filtered later
            return True

        # Tolerate half a year under a stated minimum and one year over a stated maximum.
        candidate = self.candidate_years

        if min_years is not None and candidate < min_years - 0.5:
            return False

        if max_years is not None and candidate > max_years + 1.0:
            return False

        return True

    def get_experience_fit_score(self, job: JobPosting) -> float:
        """Score how well experience matches (0-100)."""
        min_years, max_years = ExperienceParser.parse_from_job(job)

        if min_years is None and max_years is None:
            return 70.0  # Neutral score

        candidate = self.candidate_years

        # Penalize senior roles heavily
        if ExperienceParser.is_senior_role(job.title, self.excluded_keywords):
            return 10.0

        # Perfect match: candidate in range
        if (min_years is None or candidate >= min_years) and (max_years is None or candidate <= max_years):
            return 100.0

        # Close match: within 1 year
        if min_years is not None and candidate >= min_years - 1:
            return 80.0
        if max_years is not None and candidate <= max_years + 1:
            return 80.0

        # Further away
        if min_years is not None:
            gap = min_years - candidate
            return max(0, 60 - gap * 20)
        if max_years is not None:
            gap = candidate - max_years
            return max(0, 60 - gap * 20)

        return 50.0