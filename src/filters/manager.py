"""Filter manager to coordinate all filters."""
from __future__ import annotations

import logging
from typing import Any

from src.config import Config
from src.filters.date_filter import DateFilter, DateParser
from src.filters.experience_filter import ExperienceFilter
from src.filters.url_validator import Deduplicator, URLValidator
from src.sources.base import JobPosting

logger = logging.getLogger(__name__)


class FilterManager:
    """Coordinates all job filters."""

    def __init__(self, config: Config):
        self.config = config
        self.date_filter = DateFilter(max_age_days=config.max_posting_age_days)
        self.experience_filter = ExperienceFilter(
            candidate_months=config.experience_months,
            excluded_keywords=config.excluded_seniority_keywords,
        )
        self.url_validator = URLValidator()
        self.deduplicator = Deduplicator()

    def process(self, jobs: list[JobPosting], reference_date: Any = None) -> tuple[list[JobPosting], dict[str, int]]:
        """
        Run all filters on jobs.
        Returns (filtered_jobs, stats_dict).
        """
        stats = {
            "total_input": len(jobs),
            "after_dedup": 0,
            "after_url_validation": 0,
            "after_date_filter": 0,
            "after_experience_filter": 0,
            "rejected_no_date": 0,
            "rejected_old": 0,
            "rejected_experience": 0,
            "rejected_invalid_url": 0,
            "rejected_duplicate": 0,
        }

        # 1. Deduplicate
        unique_jobs, duplicates = self.deduplicator.deduplicate(jobs)
        stats["rejected_duplicate"] = len(duplicates)
        stats["after_dedup"] = len(unique_jobs)
        logger.info(f"Deduplication: {len(unique_jobs)} unique, {len(duplicates)} duplicates removed")

        # 2. Validate URLs
        url_valid = []
        url_rejected = []
        for job in unique_jobs:
            is_valid, reason = self.url_validator.validate_job_url(job)
            if is_valid:
                url_valid.append(job)
            else:
                url_rejected.append(job)
                logger.debug(f"Rejected URL: {job.title} - {reason}")

        stats["rejected_invalid_url"] = len(url_rejected)
        stats["after_url_validation"] = len(url_valid)
        logger.info(f"URL validation: {len(url_valid)} valid, {len(url_rejected)} rejected")

        # 3. Date filter
        date_valid, date_rejected = self.date_filter.filter(url_valid, reference_date)
        # Separate no-date from too-old
        no_date = [j for j in date_rejected if j.posted_date is None]
        too_old = [j for j in date_rejected if j.posted_date is not None]
        stats["rejected_no_date"] = len(no_date)
        stats["rejected_old"] = len(too_old)
        stats["after_date_filter"] = len(date_valid)
        logger.info(f"Date filter: {len(date_valid)} within {self.config.max_posting_age_days} days, {len(no_date)} no date, {len(too_old)} too old")

        # 4. Experience filter
        exp_valid, exp_rejected = self.experience_filter.filter(date_valid)
        stats["rejected_experience"] = len(exp_rejected)
        stats["after_experience_filter"] = len(exp_valid)
        logger.info(f"Experience filter: {len(exp_valid)} match, {len(exp_rejected)} rejected")

        return exp_valid, stats

    def reset_deduplicator(self):
        """Reset deduplicator for new run."""
        self.deduplicator.reset()

    def add_seen_jobs(self, jobs: list[JobPosting]):
        """Add jobs to deduplicator seen set."""
        for job in jobs:
            self.deduplicator.add_seen(job)