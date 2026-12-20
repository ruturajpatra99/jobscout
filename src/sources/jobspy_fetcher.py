"""JobSpy-based job fetcher for LinkedIn, Indeed, Naukri, Glassdoor."""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from jobspy import scrape_jobs
from tenacity import retry, stop_after_attempt, wait_exponential

from src.sources.base import BaseJobFetcher, FetcherRegistry, JobPosting

logger = logging.getLogger(__name__)


@FetcherRegistry.register("jobspy")
class JobSpyFetcher(BaseJobFetcher):
    """Fetcher using python-jobspy for multiple job boards."""

    def __init__(self, config: dict[str, Any]):
        super().__init__(config, "jobspy")
        self.sites = config.get("sites", ["linkedin", "indeed", "naukri", "glassdoor"])
        self.results_wanted = config.get("results_wanted", 100)
        self.hours_old = config.get("hours_old", 168)
        self.country_indeed = config.get("country_indeed", "india")

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=10),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    def _scrape_with_retry(self, search_term: str, location: str) -> pd.DataFrame:
        """Scrape jobs with retry logic."""
        logger.info(f"Scraping {search_term} in {location} from {self.sites}")
        return scrape_jobs(
            site_name=self.sites,
            search_term=search_term,
            location=location,
            results_wanted=self.results_wanted,
            hours_old=self.hours_old,
            country_indeed=self.country_indeed,
            linkedin_fetch_description=True,
        )

    def fetch(self, search_params: dict[str, Any]) -> list[JobPosting]:
        """Fetch jobs for given search terms and locations."""
        search_terms = search_params.get("search_terms", [])
        locations = search_params.get("locations", [])

        all_jobs: list[JobPosting] = []

        for term in search_terms:
            for loc in locations:
                try:
                    df = self._scrape_with_retry(term, loc)
                    if df.empty:
                        logger.info(f"No results for '{term}' in '{loc}'")
                        continue

                    jobs = self._normalize_dataframe(df, term, loc)
                    all_jobs.extend(jobs)
                    logger.info(f"Found {len(jobs)} jobs for '{term}' in '{loc}'")

                    # Rate limiting
                    time.sleep(1)

                except Exception as e:
                    logger.error(f"Error fetching '{term}' in '{loc}': {e}")
                    continue

        logger.info(f"Total jobs fetched from JobSpy: {len(all_jobs)}")
        return all_jobs

    def _normalize_dataframe(self, df: pd.DataFrame, search_term: str, location: str) -> list[JobPosting]:
        """Convert JobSpy DataFrame to JobPosting objects."""
        jobs = []

        def safe_str(value: Any, default: str = "") -> str:
            """Safely convert value to string, handling NaN floats."""
            if value is None or pd.isna(value):
                return default
            return str(value).strip()

        for _, row in df.iterrows():
            try:
                # Parse posted date
                posted_date = self._parse_posted_date(row.get("date_posted"))

                # Skip if no date or too old (handled by filter later)
                if posted_date is None:
                    logger.debug(f"No date for job: {row.get('title', 'unknown')}")
                    continue

                # Build apply URL - prefer direct URL for search sites where job_url is a search page
                job_url = row.get("job_url")
                job_url_direct = row.get("job_url_direct")
                site = safe_str(row.get("site"))

                # For Indeed/Naukri/Glassdoor, job_url is often a search page
                # Prefer job_url_direct for these sites
                if site in ("indeed", "naukri", "glassdoor", "linkedin"):
                    apply_url = safe_str(job_url_direct) or ""
                else:
                    apply_url = safe_str(job_url) or ""

                # Fallback for LinkedIn
                if not apply_url and site == "linkedin" and row.get("job_id"):
                    apply_url = f"https://www.linkedin.com/jobs/view/{row['job_id']}"

                # Extract experience
                exp_min, exp_max = self._parse_experience(safe_str(row.get("description")))

                job = JobPosting(
                    title=safe_str(row.get("title")),
                    company=safe_str(row.get("company")),
                    location=safe_str(row.get("location"), location),
                    description=safe_str(row.get("description")),
                    apply_url=safe_str(apply_url),
                    posted_date=posted_date,
                    source=safe_str(row.get("site"), "jobspy"),
                    source_id=safe_str(row.get("job_id") or row.get("id")),
                    salary_min=self._parse_salary(row.get("min_amount")),
                    salary_max=self._parse_salary(row.get("max_amount")),
                    salary_currency=safe_str(row.get("currency"), "INR"),
                    job_type=safe_str(row.get("job_type")),
                    experience_min_years=exp_min,
                    experience_max_years=exp_max,
                    is_remote=bool(row.get("is_remote", False)),
                    raw_data=row.to_dict(),
                )

                if self.validate_job(job):
                    jobs.append(job)

            except Exception as e:
                logger.warning(f"Error normalizing job row: {e}")
                continue

        return jobs

    def _parse_posted_date(self, date_value: Any) -> datetime | None:
        """Parse various date formats from JobSpy."""
        if date_value is None or pd.isna(date_value):
            return None

        if isinstance(date_value, datetime):
            return date_value

        # Handle datetime.date objects
        if hasattr(date_value, 'year') and hasattr(date_value, 'month') and hasattr(date_value, 'day'):
            return datetime(date_value.year, date_value.month, date_value.day)

        if isinstance(date_value, str):
            date_str = date_value.strip().lower()

            # Relative dates
            now = datetime.now()
            if "just" in date_str or "today" in date_str:
                return now
            if "yesterday" in date_str:
                return now - timedelta(days=1)

            # "X days ago", "X hours ago", "X weeks ago"
            import re
            match = re.search(r"(\d+)\s*(day|hour|week|month)s?\s*ago", date_str)
            if match:
                num = int(match.group(1))
                unit = match.group(2)
                if unit == "day":
                    return now - timedelta(days=num)
                elif unit == "hour":
                    return now - timedelta(hours=num)
                elif unit == "week":
                    return now - timedelta(weeks=num)
                elif unit == "month":
                    return now - timedelta(days=num * 30)

            # Try ISO format
            try:
                return datetime.fromisoformat(date_str.replace("z", "+00:00"))
            except ValueError:
                pass

            # Try common formats
            for fmt in ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%B %d, %Y", "%d %B %Y"]:
                try:
                    return datetime.strptime(date_str, fmt)
                except ValueError:
                    continue

        return None

    def _parse_salary(self, value: Any) -> int | None:
        """Parse salary value."""
        if value is None or pd.isna(value):
            return None
        try:
            return int(float(value))
        except (ValueError, TypeError):
            return None

    def _parse_experience(self, description: str) -> tuple[float | None, float | None]:
        """Extract experience requirements from description."""
        if not description:
            return None, None

        import re
        desc_lower = description.lower()

        # Patterns like "2+ years", "2-5 years", "0-2 years", "1 year"
        patterns = [
            r"(\d+)\s*\+\s*years?",
            r"(\d+)\s*-\s*(\d+)\s*years?",
            r"(\d+)\s*to\s*(\d+)\s*years?",
            r"minimum\s+(\d+)\s*years?",
            r"at least\s+(\d+)\s*years?",
            r"(\d+)\s*year",
        ]

        for pattern in patterns:
            match = re.search(pattern, desc_lower)
            if match:
                if len(match.groups()) == 2:
                    return float(match.group(1)), float(match.group(2))
                else:
                    return float(match.group(1)), float(match.group(1)) + 5

        return None, None


def create_jobspy_fetcher(config: dict[str, Any]) -> JobSpyFetcher:
    """Factory function for JobSpy fetcher."""
    return JobSpyFetcher(config)