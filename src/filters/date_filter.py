"""Date parsing and filtering for job postings."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from src.sources.base import JobPosting


class DateParser:
    """Parses various date formats from job postings."""

    RELATIVE_PATTERNS = [
        (r"just\s+posted", 0),
        (r"today", 0),
        (r"yesterday", 1),
        (r"(\d+)\s*days?\s*ago", lambda m: int(m.group(1))),
        (r"(\d+)\s*hours?\s*ago", lambda m: int(m.group(1)) / 24),
        (r"(\d+)\s*weeks?\s*ago", lambda m: int(m.group(1)) * 7),
        (r"(\d+)\s*months?\s*ago", lambda m: int(m.group(1)) * 30),
        (r"a\s+day\s+ago", 1),
        (r"a\s+week\s+ago", 7),
        (r"a\s+month\s+ago", 30),
    ]

    ISO_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T|$)")

    @classmethod
    def parse(cls, date_value: Any, reference_date: datetime | None = None) -> datetime | None:
        """Parse date from various formats."""
        if reference_date is None:
            reference_date = datetime.now()

        if date_value is None:
            return None

        # Already a datetime
        if isinstance(date_value, datetime):
            return date_value

        # Pandas timestamp
        if hasattr(date_value, "to_pydatetime"):
            return date_value.to_pydatetime()

        # String parsing
        if isinstance(date_value, str):
            date_str = date_value.strip()

            # Try relative patterns (case-insensitive)
            for pattern, days_func in cls.RELATIVE_PATTERNS:
                match = re.search(pattern, date_str, re.IGNORECASE)
                if match:
                    if callable(days_func):
                        days = days_func(match)
                    else:
                        days = days_func
                    return reference_date - timedelta(days=days)

            # Try ISO format (preserve case for 'T' separator)
            if cls.ISO_PATTERN.match(date_str):
                try:
                    return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                except ValueError:
                    pass

            # Try common formats (lowercase for month names)
            date_str_lower = date_str.lower()
            for fmt in [
                "%Y-%m-%d",
                "%d/%m/%Y",
                "%m/%d/%Y",
                "%B %d, %Y",
                "%d %B %Y",
                "%b %d, %Y",
                "%d %b %Y",
                "%Y/%m/%d",
            ]:
                try:
                    return datetime.strptime(date_str_lower, fmt)
                except ValueError:
                    continue

            # Try common formats
            for fmt in [
                "%Y-%m-%d",
                "%d/%m/%Y",
                "%m/%d/%Y",
                "%B %d, %Y",
                "%d %B %Y",
                "%b %d, %Y",
                "%d %b %Y",
                "%Y/%m/%d",
            ]:
                try:
                    return datetime.strptime(date_str, fmt)
                except ValueError:
                    continue

        return None


class DateFilter:
    """Filters jobs by posting age."""

    def __init__(self, max_age_days: int = 7):
        self.max_age_days = max_age_days

    def filter(self, jobs: list[JobPosting], reference_date: datetime | None = None) -> tuple[list[JobPosting], list[JobPosting]]:
        """
        Filter jobs by age.
        Returns (valid_jobs, rejected_jobs).
        """
        if reference_date is None:
            reference_date = datetime.now()

        cutoff = reference_date - timedelta(days=self.max_age_days)
        valid = []
        rejected = []

        for job in jobs:
            if job.posted_date is None:
                rejected.append(job)
                continue

            # Handle aware vs naive datetimes
            job_date = job.posted_date
            check_cutoff = cutoff
            if job_date.tzinfo is not None and check_cutoff.tzinfo is None:
                job_date = job_date.replace(tzinfo=None)
            elif job_date.tzinfo is None and check_cutoff.tzinfo is not None:
                check_cutoff = check_cutoff.replace(tzinfo=None)

            if job_date >= check_cutoff:
                valid.append(job)
            else:
                rejected.append(job)

        return valid, rejected

    def is_within_age(self, job: JobPosting, reference_date: datetime | None = None) -> bool:
        """Check if a single job is within age limit."""
        if reference_date is None:
            reference_date = datetime.now()

        if job.posted_date is None:
            return False

        cutoff = reference_date - timedelta(days=self.max_age_days)

        # Handle aware vs naive datetimes
        job_date = job.posted_date
        if job_date.tzinfo is not None and cutoff.tzinfo is None:
            job_date = job_date.replace(tzinfo=None)
        elif job_date.tzinfo is None and cutoff.tzinfo is not None:
            cutoff = cutoff.replace(tzinfo=None)

        return job_date >= cutoff