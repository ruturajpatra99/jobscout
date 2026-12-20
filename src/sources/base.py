"""Base classes for job fetchers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlparse


@dataclass
class JobPosting:
    """Normalized job posting from any source."""
    title: str
    company: str
    location: str
    description: str
    apply_url: str
    posted_date: datetime | None = None
    source: str = ""
    source_id: str = ""
    salary_min: int | None = None
    salary_max: int | None = None
    salary_currency: str = "INR"
    job_type: str = ""  # full-time, part-time, contract, etc.
    experience_min_years: float | None = None
    experience_max_years: float | None = None
    is_remote: bool = False
    raw_data: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # Validate apply_url
        if self.apply_url:
            parsed = urlparse(self.apply_url)
            if not parsed.scheme or not parsed.netloc:
                self.apply_url = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "description": self.description,
            "apply_url": self.apply_url,
            "posted_date": self.posted_date.isoformat() if self.posted_date else None,
            "source": self.source,
            "source_id": self.source_id,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "salary_currency": self.salary_currency,
            "job_type": self.job_type,
            "experience_min_years": self.experience_min_years,
            "experience_max_years": self.experience_max_years,
            "is_remote": self.is_remote,
            "raw_data": self.raw_data,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobPosting":
        posted = data.get("posted_date")
        if posted and isinstance(posted, str):
            posted = datetime.fromisoformat(posted)
        return cls(
            title=data["title"],
            company=data["company"],
            location=data["location"],
            description=data["description"],
            apply_url=data["apply_url"],
            posted_date=posted,
            source=data.get("source", ""),
            source_id=data.get("source_id", ""),
            salary_min=data.get("salary_min"),
            salary_max=data.get("salary_max"),
            salary_currency=data.get("salary_currency", "INR"),
            job_type=data.get("job_type", ""),
            experience_min_years=data.get("experience_min_years"),
            experience_max_years=data.get("experience_max_years"),
            is_remote=data.get("is_remote", False),
            raw_data=data.get("raw_data", {}),
        )


class BaseJobFetcher(ABC):
    """Abstract base class for job fetchers."""

    def __init__(self, config: dict[str, Any], name: str):
        self.config = config
        self.name = name

    @abstractmethod
    def fetch(self, search_params: dict[str, Any]) -> list[JobPosting]:
        """Fetch jobs matching search parameters."""
        pass

    def validate_job(self, job: JobPosting) -> bool:
        """Basic validation for fetched jobs."""
        if not job.title or not job.company:
            return False
        if not job.apply_url:
            return False
        return True


class FetcherRegistry:
    """Registry for job fetchers."""

    _fetchers: dict[str, type[BaseJobFetcher]] = {}

    @classmethod
    def register(cls, name: str):
        def decorator(fetcher_cls: type[BaseJobFetcher]):
            cls._fetchers[name] = fetcher_cls
            return fetcher_cls
        return decorator

    @classmethod
    def get(cls, name: str) -> type[BaseJobFetcher] | None:
        return cls._fetchers.get(name)

    @classmethod
    def all(cls) -> dict[str, type[BaseJobFetcher]]:
        return cls._fetchers.copy()