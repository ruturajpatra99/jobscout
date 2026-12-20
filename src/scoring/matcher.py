"""Skill-to-job matching scorer."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from src.config import Config, SkillsConfig
from src.filters.experience_filter import ExperienceFilter
from src.sources.base import JobPosting

logger = logging.getLogger(__name__)

SKILL_WEIGHT = 0.7
EXPERIENCE_WEIGHT = 0.3


@dataclass
class MatchResult:
    """Result of skill-to-job matching."""
    score: float  # 0-100
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    matched_categories: dict[str, list[str]] = field(default_factory=dict)
    category_scores: dict[str, float] = field(default_factory=dict)


class SkillExtractor:
    """Find configured skills inside job text."""

    @staticmethod
    def extract_skills(text: str, skill_list: list[str]) -> list[str]:
        """Find skills from a predefined list in text."""
        if not text:
            return []

        text_lower = text.lower()
        found = []

        for skill in skill_list:
            pattern = r"\b" + re.escape(skill.lower()) + r"\b"
            if re.search(pattern, text_lower):
                found.append(skill)

        return found

    @staticmethod
    def extract_all_skills(text: str, skills_config: SkillsConfig) -> dict[str, list[str]]:
        """Extract skills by category."""
        result = {}
        for category, skills in skills_config.all_skills().items():
            found = SkillExtractor.extract_skills(text, skills)
            if found:
                result[category] = found
        return result


class SkillMatcher:
    """Scores jobs against your skill categories."""

    def __init__(self, config: Config):
        self.config = config
        self.skills_config = config.skills
        self.weights = self.skills_config.weights()
        self.total_weight = sum(self.weights.values()) or 1
        self.experience_filter = ExperienceFilter(
            candidate_months=config.experience_months,
            excluded_keywords=config.excluded_seniority_keywords,
        )

    def match(self, job: JobPosting) -> MatchResult:
        """Score a job against the configured skills."""
        text = f"{job.title} {job.description}"
        all_skills = self.skills_config.all_skills()

        matched_by_cat = SkillExtractor.extract_all_skills(text, self.skills_config)

        category_scores = {}
        all_matched = []
        all_possible = []

        for category, possible_skills in all_skills.items():
            # Iterate every category, not just the ones with hits, so a category
            # you match none of still shows up in missing_skills. Unmatched
            # categories add 0 to the weighted score, so this does not change it.
            skills = matched_by_cat.get(category, [])
            all_possible.extend(possible_skills)
            all_matched.extend(skills)

            if possible_skills:
                category_scores[category] = (len(skills) / len(possible_skills)) * 100
            else:
                category_scores[category] = 0

        missing = [s for s in all_possible if s not in all_matched]

        weighted_score = 0.0
        for category, score in category_scores.items():
            weighted_score += score * (self.weights.get(category, 0) / self.total_weight)

        exp_score = self.experience_filter.get_experience_fit_score(job)
        final_score = SKILL_WEIGHT * weighted_score + EXPERIENCE_WEIGHT * exp_score
        final_score = min(100.0, max(0.0, final_score))

        return MatchResult(
            score=final_score,
            matched_skills=sorted(set(all_matched)),
            missing_skills=sorted(set(missing)),
            matched_categories=matched_by_cat,
            category_scores=category_scores,
        )

    def match_batch(self, jobs: list[JobPosting]) -> list[tuple[JobPosting, MatchResult]]:
        """Match and sort multiple jobs by score descending."""
        results = [(job, self.match(job)) for job in jobs]
        results.sort(key=lambda x: x[1].score, reverse=True)
        return results
