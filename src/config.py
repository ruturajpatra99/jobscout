"""Configuration loader for the job search pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


@dataclass
class JobTitleConfig:
    """Job titles to search for. `extra_terms` is optional."""

    search_terms: list[str]
    extra_terms: list[str] = field(default_factory=list)

    @property
    def all(self) -> list[str]:
        return self.search_terms + self.extra_terms


@dataclass
class SkillCategory:
    """A named group of skills plus how much it counts in scoring."""

    skills: list[str]
    weight: int = 1


@dataclass
class SkillsConfig:
    """Skill categories with user-chosen names.

    Category names are arbitrary; every key under `skills:` in config.yaml
    becomes a category, so scoring follows whatever you care about.
    """

    categories: dict[str, SkillCategory]

    def all_skills(self) -> dict[str, list[str]]:
        return {name: category.skills for name, category in self.categories.items()}

    def weights(self) -> dict[str, int]:
        return {name: category.weight for name, category in self.categories.items()}


@dataclass
class SourceConfig:
    jobspy: dict[str, Any] = field(default_factory=dict)
    greenhouse: dict[str, Any] = field(default_factory=dict)
    lever: dict[str, Any] = field(default_factory=dict)
    adzuna: dict[str, Any] = field(default_factory=dict)
    jsearch: dict[str, Any] = field(default_factory=dict)
    serpapi: dict[str, Any] = field(default_factory=dict)


@dataclass
class OutputConfig:
    directory: str = "output"
    markdown_file: str = "jobs_latest.md"
    excel_file_pattern: str = "jobs_{timestamp}.xlsx"
    csv_file: str = "jobs_latest.csv"
    db_path: str = "data/jobs.db"


@dataclass
class LoggingConfig:
    level: str = "INFO"
    file_pattern: str = "pipeline_{timestamp}.log"
    scheduled_file_pattern: str = "scheduled_run.log"


@dataclass
class Config:
    experience_months: int
    max_posting_age_days: int
    job_titles: JobTitleConfig
    locations: list[str]
    skills: SkillsConfig
    excluded_seniority_keywords: list[str] = field(default_factory=list)
    sources: SourceConfig = field(default_factory=SourceConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    @classmethod
    def load(cls, config_path: str | Path = "config.yaml") -> "Config":
        """Load configuration from YAML file and environment variables."""
        config_path = Path(config_path)
        load_dotenv(config_path.parent / ".env")

        with open(config_path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        job_titles_raw = raw.get("job_titles") or {}
        job_titles = JobTitleConfig(
            search_terms=list(job_titles_raw.get("search_terms") or []),
            extra_terms=list(job_titles_raw.get("extra_terms") or []),
        )

        skills_raw = raw.get("skills") or {}
        skills = SkillsConfig(
            categories={
                name: SkillCategory(**category) for name, category in skills_raw.items()
            }
        )

        return cls(
            experience_months=int(raw["experience_months"]),
            max_posting_age_days=int(raw["max_posting_age_days"]),
            job_titles=job_titles,
            locations=list(raw.get("locations") or []),
            excluded_seniority_keywords=list(raw.get("excluded_seniority_keywords") or []),
            skills=skills,
            sources=SourceConfig(**(raw.get("sources") or {})),
            output=OutputConfig(**(raw.get("output") or {})),
            logging=LoggingConfig(**(raw.get("logging") or {})),
        )
