"""URL validation for job apply links."""
from __future__ import annotations

import re
from urllib.parse import urlparse

from src.sources.base import JobPosting


class URLValidator:
    """Validates and normalizes job application URLs."""

    # Patterns for direct ATS/company career pages
    DIRECT_ATS_PATTERNS = [
        r".*greenhouse\.io.*",
        r".*lever\.co.*",
        r".*workday\.com.*",
        r".*ashbyhq\.com.*",
        r".*smartrecruiters\.com.*",
        r".*icims\.com.*",
        r".*bamboohr\.com.*",
        r".*jobvite\.com.*",
        r".*taleo\.net.*",
        r".*successfactors\.com.*",
        r".*myworkdayjobs\.com.*",
        r".*careers\..*",
        r".*jobs\..*",
    ]

    # Patterns for search/aggregator pages (not direct apply)
    SEARCH_URL_PATTERNS = [
        r".*linkedin\.com/jobs/search.*",
        r".*indeed\.com/jobs\?.*",
        r".*naukri\.com/job-listings.*",
        r".*glassdoor\.com/Job/jobs\.htm.*",
        r".*monster\.com/jobs/search.*",
        r".*ziprecruiter\.com/jobs-search.*",
        r".*simplyhired\.com/search.*",
        r".*careerbuilder\.com/jobs.*",
        r".*dice\.com/jobs.*",
    ]

    # Minimum URL length
    MIN_URL_LENGTH = 20

    @classmethod
    def is_valid(cls, url: str) -> bool:
        """Check if URL is a valid, well-formed URL."""
        if not url or not isinstance(url, str):
            return False

        url = url.strip()
        if len(url) < cls.MIN_URL_LENGTH:
            return False

        try:
            parsed = urlparse(url)
            if not parsed.scheme or not parsed.netloc:
                return False
            if parsed.scheme not in ("http", "https"):
                return False
            return True
        except Exception:
            return False

    @classmethod
    def is_direct_apply(cls, url: str) -> bool:
        """Check if URL appears to be a direct application link."""
        if not cls.is_valid(url):
            return False

        url_lower = url.lower()

        # Check for search/aggregator patterns (exclude these)
        for pattern in cls.SEARCH_URL_PATTERNS:
            if re.match(pattern, url_lower):
                return False

        # Check for direct ATS patterns (prefer these)
        for pattern in cls.DIRECT_ATS_PATTERNS:
            if re.match(pattern, url_lower):
                return True

        # If it's a company domain with /jobs/ or /careers/ path, likely direct
        parsed = urlparse(url_lower)
        path = parsed.path
        if any(keyword in path for keyword in ["/job/", "/jobs/", "/career/", "/careers/", "/apply/", "/position/"]):
            # Additional check: not a search results page
            if "search" not in path and "list" not in path and "?" not in url:
                return True

        return False

    @classmethod
    def score_url(cls, url: str) -> float:
        """Score URL quality (0-100). Higher = more likely direct apply."""
        if not cls.is_valid(url):
            return 0.0

        if not cls.is_direct_apply(url):
            return 20.0

        url_lower = url.lower()
        score = 50.0

        # Bonus for known ATS
        for pattern in cls.DIRECT_ATS_PATTERNS:
            if re.match(pattern, url_lower):
                score += 30
                break

        # Bonus for company career page pattern
        parsed = urlparse(url_lower)
        if any(kw in parsed.path for kw in ["/careers/", "/jobs/"]):
            score += 15

        # Penalty for tracking parameters (often indicate redirect)
        if "utm_" in url_lower or "ref=" in url_lower or "source=" in url_lower:
            score -= 10

        return min(100.0, max(0.0, score))

    @classmethod
    def validate_job_url(cls, job: JobPosting) -> tuple[bool, str]:
        """Validate job's apply_url. Returns (is_valid, reason)."""
        if not job.apply_url:
            return False, "Missing apply_url"

        if not cls.is_valid(job.apply_url):
            return False, f"Invalid URL format: {job.apply_url}"

        # Allow search/aggregator URLs as valid apply links
        # These are legitimate job links even if not direct ATS URLs
        if cls.is_valid(job.apply_url):
            return True, "Valid job application URL"

        return False, "Invalid URL"


class Deduplicator:
    """Deduplicates job postings based on multiple signals."""

    def __init__(self):
        self.seen_signatures: set[str] = set()

    def _generate_signature(self, job: JobPosting) -> str:
        """Generate a deduplication signature for a job."""
        # Normalize components
        title = re.sub(r"[^a-z0-9]", "", job.title.lower())
        company = re.sub(r"[^a-z0-9]", "", job.company.lower())
        location = re.sub(r"[^a-z0-9]", "", job.location.lower())

        # Use source_id if available (most reliable) - but only for same-source dedup
        if job.source_id:
            return f"{job.source}:{job.source_id}"

        # Otherwise use title+company+location
        return f"{title}:{company}:{location}"

    def _generate_content_signature(self, job: JobPosting) -> str:
        """Generate a content-based signature (title+company+location) for cross-source dedup."""
        title = re.sub(r"[^a-z0-9]", "", job.title.lower())
        company = re.sub(r"[^a-z0-9]", "", job.company.lower())
        # More aggressive location normalization - just first word (city)
        location_parts = re.sub(r"[^a-z0-9\s]", "", job.location.lower()).split()
        city = location_parts[0] if location_parts else ""
        return f"{title}:{company}:{city}"

    def deduplicate(self, jobs: list[JobPosting]) -> tuple[list[JobPosting], list[JobPosting]]:
        """Remove duplicates. Returns (unique_jobs, duplicates)."""
        unique = []
        duplicates = []
        seen_content_signatures: set[str] = set()

        for job in jobs:
            sig = self._generate_signature(job)
            content_sig = self._generate_content_signature(job)

            # Check both source_id-based and content-based signatures
            if sig in self.seen_signatures or content_sig in seen_content_signatures:
                duplicates.append(job)
            else:
                self.seen_signatures.add(sig)
                seen_content_signatures.add(content_sig)
                unique.append(job)

        return unique, duplicates

    def reset(self):
        """Clear seen signatures."""
        self.seen_signatures.clear()

    def add_seen(self, job: JobPosting):
        """Add a job signature to seen set."""
        self.seen_signatures.add(self._generate_signature(job))