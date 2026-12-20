"""ATS board fetchers (Greenhouse, Lever, etc.)."""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime
from typing import Any

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from abc import abstractmethod
from src.sources.base import BaseJobFetcher, FetcherRegistry, JobPosting

logger = logging.getLogger(__name__)


class ATSFetcher(BaseJobFetcher):
    """Base class for ATS board fetchers."""

    def __init__(self, config: dict[str, Any], name: str, base_url: str):
        super().__init__(config, name)
        self.base_url = base_url
        self.companies = config.get("companies", [])
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (compatible; JobSearchBot/1.0)"
        })

    def fetch(self, search_params: dict[str, Any]) -> list[JobPosting]:
        """Fetch jobs from ATS boards for configured companies."""
        if not self.companies:
            logger.info(f"No companies configured for {self.name}")
            return []

        all_jobs = []
        search_terms = search_params.get("search_terms", [])

        for company in self.companies:
            try:
                jobs = self._fetch_company_jobs(company, search_terms)
                all_jobs.extend(jobs)
                logger.info(f"Found {len(jobs)} jobs from {company} on {self.name}")
                time.sleep(0.5)  # Rate limiting
            except Exception as e:
                logger.error(f"Error fetching from {company} on {self.name}: {e}")
                continue

        return all_jobs

    @abstractmethod
    def _fetch_company_jobs(self, company: str, search_terms: list[str]) -> list[JobPosting]:
        pass

    def _filter_by_keywords(self, job: JobPosting, search_terms: list[str]) -> bool:
        """Filter job by search terms in title/description."""
        if not search_terms:
            return True
        text = f"{job.title} {job.description}".lower()
        return any(term.lower() in text for term in search_terms)


@FetcherRegistry.register("greenhouse")
class GreenhouseFetcher(ATSFetcher):
    """Fetcher for Greenhouse job boards."""

    def __init__(self, config: dict[str, Any]):
        super().__init__(config, "greenhouse", "https://boards-api.greenhouse.io/v1/boards")

    @retry(wait=wait_exponential(multiplier=1, min=1, max=5), stop=stop_after_attempt(3))
    def _fetch_company_jobs(self, company: str, search_terms: list[str]) -> list[JobPosting]:
        url = f"{self.base_url}/{company}/jobs"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()

        jobs = []
        for job_data in data.get("jobs", []):
            try:
                posted_date = self._parse_date(job_data.get("updated_at"))
                if not posted_date:
                    continue

                apply_url = job_data.get("absolute_url", "")
                location = self._format_location(job_data.get("location", {}))

                job = JobPosting(
                    title=job_data.get("title", ""),
                    company=company,
                    location=location,
                    description=job_data.get("content", ""),
                    apply_url=apply_url,
                    posted_date=posted_date,
                    source="greenhouse",
                    source_id=str(job_data.get("id", "")),
                    is_remote=any(
                        "remote" in str(m).lower() for m in job_data.get("metadata") or []
                    ),
                    raw_data=job_data,
                )

                if self.validate_job(job) and self._filter_by_keywords(job, search_terms):
                    jobs.append(job)

            except Exception as e:
                logger.warning(f"Error parsing Greenhouse job: {e}")
                continue

        return jobs

    def _parse_date(self, date_str: str | None) -> datetime | None:
        if not date_str:
            return None
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except ValueError:
            return None

    def _format_location(self, location: dict) -> str:
        parts = []
        if location.get("name"):
            parts.append(location["name"])
        if location.get("city"):
            parts.append(location["city"])
        if location.get("state"):
            parts.append(location["state"])
        if location.get("country"):
            parts.append(location["country"])
        return ", ".join(parts) if parts else "Remote"


@FetcherRegistry.register("lever")
class LeverFetcher(ATSFetcher):
    """Fetcher for Lever job boards."""

    def __init__(self, config: dict[str, Any]):
        super().__init__(config, "lever", "https://api.lever.co/v0/postings")

    @retry(wait=wait_exponential(multiplier=1, min=1, max=5), stop=stop_after_attempt(3))
    def _fetch_company_jobs(self, company: str, search_terms: list[str]) -> list[JobPosting]:
        url = f"{self.base_url}/{company}"
        params = {"mode": "json"}
        response = self.session.get(url, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()

        jobs = []
        for job_data in data:
            try:
                posted_date = self._parse_date(job_data.get("createdAt"))
                if not posted_date:
                    continue

                apply_url = job_data.get("applyUrl") or job_data.get("hostedUrl", "")
                location = self._format_location(job_data.get("categories", {}).get("location", ""))

                job = JobPosting(
                    title=job_data.get("text", ""),
                    company=company,
                    location=location,
                    description=job_data.get("descriptionPlain", ""),
                    apply_url=apply_url,
                    posted_date=posted_date,
                    source="lever",
                    source_id=job_data.get("id", ""),
                    is_remote="remote" in location.lower(),
                    raw_data=job_data,
                )

                if self.validate_job(job) and self._filter_by_keywords(job, search_terms):
                    jobs.append(job)

            except Exception as e:
                logger.warning(f"Error parsing Lever job: {e}")
                continue

        return jobs

    def _parse_date(self, timestamp: int | None) -> datetime | None:
        if timestamp is None:
            return None
        try:
            return datetime.fromtimestamp(timestamp / 1000)
        except (ValueError, OSError):
            return None

    def _format_location(self, location: str) -> str:
        return location if location else "Remote"


def create_greenhouse_fetcher(config: dict[str, Any]) -> GreenhouseFetcher:
    return GreenhouseFetcher(config)


def create_lever_fetcher(config: dict[str, Any]) -> LeverFetcher:
    return LeverFetcher(config)