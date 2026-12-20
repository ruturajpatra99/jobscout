"""Unit tests for the job search pipeline."""
from __future__ import annotations

import pytest
from datetime import datetime, timedelta, date
from pathlib import Path
import tempfile

from src.config import (
    Config,
    JobTitleConfig,
    LoggingConfig,
    OutputConfig,
    SkillCategory,
    SkillsConfig,
    SourceConfig,
)
from src.filters.date_filter import DateParser, DateFilter
from src.filters.experience_filter import ExperienceParser, ExperienceFilter
from src.filters.url_validator import URLValidator, Deduplicator
from src.scoring.matcher import MatchResult, SkillMatcher
from src.sources.base import JobPosting
from src.storage.database import JobDatabase


def build_config(
    experience_months: int = 24,
    excluded_seniority_keywords: list[str] | None = None,
    skills: SkillsConfig | None = None,
) -> Config:
    """A Config with two arbitrarily named skill categories."""
    if skills is None:
        skills = SkillsConfig(categories={
            "analytics": SkillCategory(skills=["SQL", "Python", "Excel"], weight=3),
            "tooling": SkillCategory(skills=["Tableau", "Power BI"], weight=2),
            "cloud": SkillCategory(skills=["AWS", "GCP"], weight=1),
        })
    return Config(
        experience_months=experience_months,
        max_posting_age_days=7,
        job_titles=JobTitleConfig(search_terms=["Analyst"]),
        locations=["Test City"],
        excluded_seniority_keywords=excluded_seniority_keywords or ["senior", "lead"],
        skills=skills,
        sources=SourceConfig(),
        output=OutputConfig(),
        logging=LoggingConfig(),
    )


def make_job(**overrides) -> JobPosting:
    fields = dict(
        source="test", source_id="1", title="Analyst", company="Acme",
        location="Test City", description="", apply_url="https://acme.example/job/1",
    )
    fields.update(overrides)
    return JobPosting(**fields)


class TestDateParser:
    """Tests for date parsing."""

    def test_relative_days_ago(self):
        parser = DateParser()
        result = parser.parse("3 days ago")
        assert result is not None
        expected = (datetime.now() - timedelta(days=3)).date()
        assert result.date() == expected

    def test_relative_just_posted(self):
        parser = DateParser()
        result = parser.parse("Just posted")
        assert result is not None
        assert result.date() == datetime.now().date()

    def test_relative_today(self):
        parser = DateParser()
        result = parser.parse("Today")
        assert result is not None
        assert result.date() == datetime.now().date()

    def test_relative_yesterday(self):
        parser = DateParser()
        result = parser.parse("Yesterday")
        assert result is not None
        expected = (datetime.now() - timedelta(days=1)).date()
        assert result.date() == expected

    def test_relative_week_ago(self):
        parser = DateParser()
        result = parser.parse("1 week ago")
        assert result is not None
        expected = (datetime.now() - timedelta(weeks=1)).date()
        assert result.date() == expected

    def test_relative_month_ago(self):
        parser = DateParser()
        result = parser.parse("2 months ago")
        assert result is not None
        # Approximate - 2 months ~ 60 days
        expected = (datetime.now() - timedelta(days=60)).date()
        assert abs((result.date() - expected).days) <= 2

    def test_iso_format(self):
        parser = DateParser()
        result = parser.parse("2024-01-15")
        assert result is not None
        assert result.date() == date(2024, 1, 15)

    def test_iso_with_time(self):
        parser = DateParser()
        # Python fromisoformat requires timezone-aware format or space separator for T
        result = parser.parse("2024-01-15T10:30:00+00:00")
        assert result is not None
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15
        assert result.hour == 10
        assert result.minute == 30

    def test_invalid_date(self):
        parser = DateParser()
        result = parser.parse("not a date")
        assert result is None

    def test_parse_returns_datetime(self):
        """Verify parse returns datetime, not date."""
        parser = DateParser()
        result = parser.parse("2024-01-15")
        assert isinstance(result, datetime)
        assert not isinstance(result, date) or isinstance(result, datetime)


class TestDateFilter:
    """Tests for date filtering."""

    def test_within_max_age(self):
        filt = DateFilter(max_age_days=7)
        assert filt.is_within_age(make_job(posted_date=datetime.now() - timedelta(days=3))) is True

    def test_exactly_max_age(self):
        filt = DateFilter(max_age_days=7)
        reference = datetime(2026, 1, 20, 12, 0, 0)
        assert filt.is_within_age(
            make_job(posted_date=reference - timedelta(days=7)), reference_date=reference
        ) is True

    def test_one_second_beyond_max_age(self):
        filt = DateFilter(max_age_days=7)
        reference = datetime(2026, 1, 20, 12, 0, 0)
        assert filt.is_within_age(
            make_job(posted_date=reference - timedelta(days=7, seconds=1)), reference_date=reference
        ) is False

    def test_beyond_max_age(self):
        filt = DateFilter(max_age_days=7)
        assert filt.is_within_age(make_job(posted_date=datetime.now() - timedelta(days=8))) is False

    def test_none_date(self):
        filt = DateFilter(max_age_days=7)
        assert filt.is_within_age(make_job(posted_date=None)) is False

    def test_filter_method(self):
        """Test the filter method returns valid and rejected lists."""
        filt = DateFilter(max_age_days=7)
        jobs = [
            make_job(source_id="1", title="Recent", posted_date=datetime.now() - timedelta(days=3)),
            make_job(source_id="2", title="Old", posted_date=datetime.now() - timedelta(days=10)),
            make_job(source_id="3", title="NoDate", posted_date=None),
        ]
        valid, rejected = filt.filter(jobs)
        assert len(valid) == 1
        assert len(rejected) == 2


class TestExperienceParser:
    """Tests for experience parsing."""

    def test_explicit_range(self):
        min_y, max_y = ExperienceParser().parse_from_text("2-5 years")
        assert min_y == 2
        assert max_y == 5

    def test_single_number(self):
        min_y, max_y = ExperienceParser().parse_from_text("3 years experience")
        assert min_y == 3
        assert max_y is not None  # Returns max as min + 3

    def test_freshers(self):
        min_y, max_y = ExperienceParser().parse_from_text("Freshers welcome")
        assert min_y == 0
        assert max_y is not None

    def test_zero_to_two(self):
        min_y, max_y = ExperienceParser().parse_from_text("0-2 years")
        assert min_y == 0
        assert max_y == 2

    def test_plus_years(self):
        min_y, max_y = ExperienceParser().parse_from_text("5+ years")
        assert min_y == 5
        assert max_y is not None

    def test_invalid(self):
        min_y, max_y = ExperienceParser().parse_from_text("Not specified")
        assert min_y is None
        assert max_y is None

    def test_parse_from_job_with_structured(self):
        """Test parsing from JobPosting with structured fields."""
        job = make_job(experience_min_years=1, experience_max_years=3)
        min_y, max_y = ExperienceParser.parse_from_job(job)
        assert min_y == 1
        assert max_y == 3

    def test_is_senior_role_defaults(self):
        assert ExperienceParser.is_senior_role("Senior Analyst") is True
        assert ExperienceParser.is_senior_role("Lead Engineer") is True
        assert ExperienceParser.is_senior_role("Junior Analyst") is False

    def test_is_senior_role_uses_given_keywords(self):
        keywords = ["staff"]
        assert ExperienceParser.is_senior_role("Staff Engineer", keywords) is True
        assert ExperienceParser.is_senior_role("Senior Engineer", keywords) is False

    def test_is_senior_role_word_boundary(self):
        # "advanced" contains "advanc"; no keyword should match as a substring.
        assert ExperienceParser.is_senior_role("Advanced Analytics Specialist") is False


class TestExperienceFilter:
    """Tests for experience filtering."""

    def test_candidate_within_range(self):
        filt = ExperienceFilter(candidate_months=24)
        job = make_job(experience_min_years=0, experience_max_years=2)
        assert filt.matches(job) is True

    def test_candidate_at_min(self):
        filt = ExperienceFilter(candidate_months=24)
        job = make_job(experience_min_years=2, experience_max_years=5)
        assert filt.matches(job) is True

    def test_candidate_below_min(self):
        filt = ExperienceFilter(candidate_months=6)
        job = make_job(experience_min_years=2, experience_max_years=5)
        assert filt.matches(job) is False

    def test_candidate_above_max(self):
        filt = ExperienceFilter(candidate_months=36)
        job = make_job(experience_min_years=0, experience_max_years=2)
        # With a 1 year buffer, 3 years still matches 0-2 (3 <= 2+1), so it passes
        assert filt.matches(job) is True

    def test_no_requirements(self):
        filt = ExperienceFilter(candidate_months=24)
        job = make_job(description="No experience mentioned",
                       experience_min_years=None, experience_max_years=None)
        assert filt.matches(job) is True

    def test_senior_keyword_exclusion(self):
        filt = ExperienceFilter(candidate_months=24)
        assert filt.matches(make_job(source_id="1", title="Senior Analyst")) is False
        assert filt.matches(make_job(source_id="2", title="Lead Engineer")) is False
        assert filt.matches(make_job(source_id="3", title="Principal Architect")) is False
        assert filt.matches(make_job(source_id="4", title="Junior Analyst")) is True
        assert filt.matches(make_job(source_id="5", title="Entry Level")) is True

    def test_configured_keywords_override_defaults(self):
        filt = ExperienceFilter(candidate_months=24, excluded_keywords=["director"])
        assert filt.matches(make_job(title="Senior Analyst")) is True
        assert filt.matches(make_job(title="Director of Analytics")) is False

    def test_empty_keywords_filter_nothing(self):
        filt = ExperienceFilter(candidate_months=24, excluded_keywords=[])
        assert filt.matches(make_job(title="Principal Architect")) is True

    def test_experience_fit_score(self):
        filt = ExperienceFilter(candidate_months=24)
        job = make_job(experience_min_years=0, experience_max_years=2)
        assert filt.get_experience_fit_score(job) >= 80

    def test_experience_fit_score_neutral_when_unknown(self):
        filt = ExperienceFilter(candidate_months=24)
        assert filt.get_experience_fit_score(make_job(description="Nothing stated")) == 70.0


class TestURLValidator:
    """Tests for URL validation."""

    def test_direct_ats_url(self):
        assert URLValidator.is_direct_apply("https://company.greenhouse.io/jobs/123") is True
        assert URLValidator.is_direct_apply("https://jobs.lever.co/company/abc") is True
        assert URLValidator.is_direct_apply("https://careers.company.com/job/123") is True

    def test_search_url_rejected(self):
        assert URLValidator.is_direct_apply("https://linkedin.com/jobs/search") is False
        assert URLValidator.is_direct_apply("https://indeed.com/jobs?q=analyst") is False
        assert URLValidator.is_direct_apply("https://naukri.com/jobs") is False

    def test_is_valid(self):
        assert URLValidator.is_valid("https://example.com/job/123") is True
        assert URLValidator.is_valid("not a url") is False
        assert URLValidator.is_valid("") is False

    def test_score_url(self):
        assert URLValidator.score_url("https://company.greenhouse.io/jobs/123") > 50
        assert URLValidator.score_url("https://linkedin.com/jobs/search") == 20

    def test_validate_job_url(self):
        is_valid, reason = URLValidator.validate_job_url(
            make_job(apply_url="https://company.greenhouse.io/jobs/123"))
        assert is_valid is True
        assert "Valid" in reason

        is_valid, reason = URLValidator.validate_job_url(
            make_job(source_id="2", apply_url="https://linkedin.com/jobs/search"))
        assert is_valid is True
        assert "Valid" in reason


class TestDeduplicator:
    """Tests for job deduplication."""

    def test_same_source_id(self):
        dedup = Deduplicator()
        job1 = make_job(source="linkedin", source_id="123", company="Acme",
                        apply_url="https://acme.example/1")
        job2 = make_job(source="linkedin", source_id="123", company="Acme",
                        apply_url="https://acme.example/1")
        assert dedup.deduplicate([job1, job2])[0] == [job1]

    def test_different_source_id(self):
        dedup = Deduplicator()
        job1 = make_job(source="linkedin", source_id="123", title="Reporting Analyst",
                        company="Acme", location="Test City", apply_url="https://acme.example/1")
        job2 = make_job(source="indeed", source_id="456", title="Ops Analyst",
                        company="Other Co", location="Second City", apply_url="https://other.example/2")
        unique, dupes = dedup.deduplicate([job1, job2])
        assert len(unique) == 2
        assert len(dupes) == 0

    def test_signature_match(self):
        """Same title+company across sources collapses to one job."""
        dedup = Deduplicator()
        job1 = make_job(source="linkedin", source_id="123", title="Reporting Analyst",
                        company="Acme Corp", location="Test City, Region",
                        apply_url="https://acme.example/1")
        job2 = make_job(source="indeed", source_id="456", title="Reporting Analyst",
                        company="Acme Corp", location="Test City",
                        apply_url="https://other.example/2")
        unique, dupes = dedup.deduplicate([job1, job2])
        assert len(unique) == 1
        assert len(dupes) == 1

    def test_add_and_check(self):
        dedup = Deduplicator()
        job = make_job(source="linkedin", source_id="123")
        unique1, _ = dedup.deduplicate([job])
        unique2, _ = dedup.deduplicate([job])
        assert len(unique1) == 1
        assert len(unique2) == 0  # Already seen

    def test_reset(self):
        dedup = Deduplicator()
        job = make_job(source="linkedin", source_id="123")
        dedup.deduplicate([job])
        dedup.reset()
        unique, _ = dedup.deduplicate([job])
        assert len(unique) == 1


class TestFilterManager:
    """FilterManager runs dedup, URL, date and experience filters in order."""

    def test_process_counts_and_rejections(self):
        from src.filters.manager import FilterManager

        fresh = datetime(2026, 1, 20, 12, 0, 0)
        manager = FilterManager(build_config(experience_months=24))
        # Distinct companies everywhere except the intentional duplicate pair:
        # dedup also collapses same title+company+city across sources.
        jobs = [
            make_job(source_id="1", title="Analyst", company="Acme",
                     apply_url="https://acme.example/job/1", posted_date=fresh),
            make_job(source_id="1", title="Analyst", company="Acme",
                     apply_url="https://acme.example/job/1", posted_date=fresh),
            make_job(source_id="2", title="Senior Analytics Lead", company="Beta",
                     apply_url="https://beta.example/job/2", posted_date=fresh),
            make_job(source_id="3", title="Analyst", company="Gamma",
                     apply_url="https://gamma.example/job/3", posted_date=None),
            make_job(source_id="4", title="Analyst", company="Delta",
                     apply_url="https://delta.example/job/4",
                     posted_date=fresh - timedelta(days=30)),
        ]

        survivors, stats = manager.process(jobs, reference_date=fresh)

        assert stats["total_input"] == 5
        assert stats["rejected_duplicate"] == 1
        assert stats["after_dedup"] == 4
        assert stats["rejected_no_date"] == 1
        assert stats["rejected_old"] == 1
        assert stats["rejected_experience"] == 1
        assert stats["after_experience_filter"] == 1
        assert [j.source_id for j in survivors] == ["1"]


class TestSkillExtractor:
    """Skills are matched on word boundaries, not substrings."""

    def test_exact_word_match(self):
        from src.scoring.matcher import SkillExtractor

        found = SkillExtractor.extract_skills("Python and MySQL experience", ["Python", "R"])
        assert found == ["Python"]

    def test_substring_is_not_a_match(self):
        from src.scoring.matcher import SkillExtractor

        # "R" must not match inside "Report" or "Azure"
        assert SkillExtractor.extract_skills("Monthly reporting in Azure", ["R"]) == []

    def test_multi_word_skill(self):
        from src.scoring.matcher import SkillExtractor

        assert SkillExtractor.extract_skills("Power BI dashboards", ["Power BI"]) == ["Power BI"]


class TestSkillMatcher:
    """Tests for skill-to-job scoring."""

    @pytest.fixture
    def matcher(self):
        return SkillMatcher(build_config())

    def test_skill_match(self, matcher):
        job = make_job(description="SQL and Python required",
                       experience_min_years=0, experience_max_years=2)
        result = matcher.match(job)
        assert result.score > 0
        assert "SQL" in result.matched_skills
        assert "Python" in result.matched_skills

    def test_no_match(self, matcher):
        job = make_job(title="Sales Associate", description="Sales CRM cold calling")
        result = matcher.match(job)
        # The experience component keeps the score above zero
        assert result.score < 50
        assert result.matched_skills == []

    def test_weighted_categories(self):
        """A heavier category must move the score more than a lighter one."""
        heavy = SkillMatcher(build_config(skills=SkillsConfig(categories={
            "core": SkillCategory(skills=["SQL"], weight=9),
            "light": SkillCategory(skills=["Tableau"], weight=1),
        })))
        scores = {
            cat: heavy.match(make_job(description=text)).score
            for cat, text in (("core", "SQL"), ("light", "Tableau"))
        }
        assert scores["core"] > scores["light"]

    def test_missing_skills_reported(self, matcher):
        result = matcher.match(make_job(description="SQL only"))
        assert "SQL" in result.matched_skills
        assert "GCP" in result.missing_skills

    def test_empty_skills_config_does_not_crash(self):
        matcher = SkillMatcher(build_config(skills=SkillsConfig(categories={})))
        result = matcher.match(make_job(description="SQL Python"))
        assert result.score == pytest.approx(0.7 * 0 + 0.3 * 70.0)
        assert result.matched_skills == []

    def test_score_is_capped(self, matcher):
        job = make_job(description="SQL Python Excel Tableau Power BI AWS GCP",
                       experience_min_years=0, experience_max_years=2)
        assert 0 <= matcher.match(job).score <= 100

    def test_match_result_structure(self, matcher):
        result = matcher.match(make_job(description="SQL Python Excel"))
        assert hasattr(result, "score")
        assert hasattr(result, "matched_skills")
        assert hasattr(result, "missing_skills")
        assert hasattr(result, "matched_categories")
        assert hasattr(result, "category_scores")
        assert isinstance(result.matched_skills, list)
        assert isinstance(result.missing_skills, list)

    def test_match_batch_sorted(self, matcher):
        jobs = [
            make_job(source_id="1", description="Cold outreach calls"),
            make_job(source_id="2", description="SQL Python Excel Tableau"),
        ]
        results = matcher.match_batch(jobs)
        assert [job.source_id for job, _ in results] == ["2", "1"]


class TestConfig:
    """Tests for config.yaml loading."""

    def test_load_minimal_yaml(self, tmp_path):
        (tmp_path / "config.yaml").write_text(
            """
experience_months: 24
max_posting_age_days: 7
job_titles:
  search_terms:
    - Analyst
    - Engineer
locations:
  - Test City
skills:
  core:
    skills: [SQL, Python]
    weight: 3
  nice_to_have:
    skills: [Tableau]
""",
            encoding="utf-8",
        )
        config = Config.load(tmp_path / "config.yaml")
        assert config.experience_months == 24
        assert config.job_titles.all == ["Analyst", "Engineer"]
        assert config.locations == ["Test City"]
        # Category names are user-chosen, and weight defaults to 1
        assert config.skills.all_skills() == {"core": ["SQL", "Python"], "nice_to_have": ["Tableau"]}
        assert config.skills.weights() == {"core": 3, "nice_to_have": 1}
        # Sections omitted from YAML fall back to defaults
        assert config.output.db_path == "data/jobs.db"
        assert config.excluded_seniority_keywords == []

    def test_missing_required_key_raises(self, tmp_path):
        (tmp_path / "config.yaml").write_text("max_posting_age_days: 7\n", encoding="utf-8")
        with pytest.raises(KeyError):
            Config.load(tmp_path / "config.yaml")


class TestJobDatabase:
    """Tests for job database operations."""

    @pytest.fixture
    def db(self):
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
            db_path = f.name
        db = JobDatabase(db_path)
        yield db
        Path(db_path).unlink(missing_ok=True)

    def test_upsert_new(self, db):
        match = MatchResult(score=85, matched_skills=["SQL"], missing_skills=[],
                            matched_categories={}, category_scores={})
        assert db.upsert_job(make_job(), match) is True

    def test_upsert_update(self, db):
        job = make_job()
        db.upsert_job(job, MatchResult(score=85, matched_skills=["SQL"]))
        is_new = db.upsert_job(job, MatchResult(score=90, matched_skills=["SQL", "Python"]))
        assert is_new is False

    def test_get_by_source_id(self, db):
        db.upsert_job(make_job(title="Analyst"), MatchResult(score=85, matched_skills=["SQL"]))
        retrieved = db.get_job("test", "1")
        assert retrieved is not None
        assert retrieved["title"] == "Analyst"

    def test_get_recent_jobs(self, db):
        for i in range(5):
            db.upsert_job(
                make_job(source_id=str(i), title=f"Job {i}", apply_url=f"https://acme.example/{i}"),
                MatchResult(score=80 + i, matched_skills=["SQL"]),
            )
        top = db.get_recent_jobs(days=7, min_score=0, limit=3)
        assert len(top) == 3
        assert top[0]["match_score"] == 84  # Highest score first

    def test_get_stats(self, db):
        db.upsert_job(make_job(), MatchResult(score=85, matched_skills=["SQL"]))
        stats = db.get_stats()
        assert stats["total"] == 1
        assert stats["active"] == 1
        assert stats["with_score"] == 1
        assert stats["avg_score"] == 85.0

    def test_applied_jobs_are_excluded(self, db):
        """Applied jobs must never come back in the unapplied export."""
        for i in range(3):
            db.upsert_job(
                make_job(source_id=str(i), posted_date=datetime.now()),
                MatchResult(score=90, matched_skills=["SQL"]),
            )
        db.mark_applied("test", "1")
        remaining = {row["source_id"] for row in db.get_unapplied_jobs(min_score=0)}
        assert remaining == {"0", "2"}

    def test_applied_survives_re_upsert(self, db):
        job = make_job(posted_date=datetime.now())
        db.upsert_job(job, MatchResult(score=90, matched_skills=["SQL"]))
        db.mark_applied("test", "1")
        # A later fetch of the same job must not reset its applied status
        db.upsert_job(job, MatchResult(score=95, matched_skills=["SQL", "Python"]))
        assert db.get_job("test", "1")["applied"] == 1


class TestResumeParser:
    """Tests for ResumeParser."""

    def test_extract_skills(self, tmp_path):
        from src.resume_parser import ResumeParser
        resume_file = tmp_path / "resume.txt"
        resume_file.write_text("Experienced Python and SQL developer with Django and React skills.", encoding="utf-8")

        parser = ResumeParser(str(resume_file))
        skills = parser.extract_skills(["Python", "Java", "SQL", "Docker"])
        assert set(skills) == {"Python", "SQL"}

    def test_estimate_experience_months(self, tmp_path):
        from src.resume_parser import ResumeParser
        resume_file = tmp_path / "resume.txt"
        resume_file.write_text("Worked as a software engineer for 3 years building web apps.", encoding="utf-8")

        parser = ResumeParser(str(resume_file))
        months = parser.estimate_experience_months()
        assert months == 36


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
