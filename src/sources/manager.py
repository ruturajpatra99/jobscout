"""Source manager to coordinate all job fetchers."""
from __future__ import annotations

import logging
from typing import Any

from src.config import Config
from src.sources.ats_fetcher import create_greenhouse_fetcher, create_lever_fetcher
from src.sources.base import BaseJobFetcher, FetcherRegistry, JobPosting
from src.sources.jobspy_fetcher import create_jobspy_fetcher

logger = logging.getLogger(__name__)


class SourceManager:
    """Manages and coordinates all job fetchers."""

    def __init__(self, config: Config):
        self.config = config
        self.fetchers: list[BaseJobFetcher] = []
        self._initialize_fetchers()

    def _initialize_fetchers(self):
        """Initialize enabled fetchers from config."""
        sources = self.config.sources

        # JobSpy fetcher
        if sources.jobspy.get("enabled", True):
            try:
                fetcher = create_jobspy_fetcher(sources.jobspy)
                self.fetchers.append(fetcher)
                logger.info("Initialized JobSpy fetcher")
            except Exception as e:
                logger.error(f"Failed to initialize JobSpy fetcher: {e}")

        # Greenhouse fetcher
        if sources.greenhouse.get("enabled", False):
            try:
                fetcher = create_greenhouse_fetcher(sources.greenhouse)
                self.fetchers.append(fetcher)
                logger.info("Initialized Greenhouse fetcher")
            except Exception as e:
                logger.error(f"Failed to initialize Greenhouse fetcher: {e}")

        # Lever fetcher
        if sources.lever.get("enabled", False):
            try:
                fetcher = create_lever_fetcher(sources.lever)
                self.fetchers.append(fetcher)
                logger.info("Initialized Lever fetcher")
            except Exception as e:
                logger.error(f"Failed to initialize Lever fetcher: {e}")

        # TODO: Add Adzuna, JSearch, SerpAPI fetchers when needed

    def fetch_all(self, search_params: dict[str, Any] | None = None) -> list[JobPosting]:
        """Fetch jobs from all enabled sources."""
        if search_params is None:
            search_params = {
                "search_terms": self.config.job_titles.all,
                "locations": self.config.locations,
            }

        all_jobs: list[JobPosting] = []

        for fetcher in self.fetchers:
            try:
                logger.info(f"Fetching from {fetcher.name}...")
                jobs = fetcher.fetch(search_params)
                all_jobs.extend(jobs)
                logger.info(f"  → Got {len(jobs)} jobs from {fetcher.name}")
            except Exception as e:
                logger.error(f"Fetcher {fetcher.name} failed: {e}")
                continue

        logger.info(f"Total jobs fetched from all sources: {len(all_jobs)}")
        return all_jobs

    def get_fetcher_names(self) -> list[str]:
        return [f.name for f in self.fetchers]