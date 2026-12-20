"""SQLite database for job persistence."""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from src.sources.base import JobPosting
from src.scoring.matcher import MatchResult
from datetime import date

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL,
    description TEXT,
    apply_url TEXT NOT NULL,
    posted_date TEXT,
    salary_min INTEGER,
    salary_max INTEGER,
    salary_currency TEXT DEFAULT 'INR',
    job_type TEXT,
    experience_min_years REAL,
    experience_max_years REAL,
    is_remote INTEGER DEFAULT 0,
    match_score REAL,
    matched_skills TEXT,  -- JSON array
    missing_skills TEXT,  -- JSON array
    matched_categories TEXT,  -- JSON object
    category_scores TEXT,  -- JSON object
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    applied INTEGER DEFAULT 0,
    applied_at TEXT,
    UNIQUE(source, source_id)
);

CREATE INDEX IF NOT EXISTS idx_jobs_posted_date ON jobs(posted_date);
CREATE INDEX IF NOT EXISTS idx_jobs_match_score ON jobs(match_score);
CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);
CREATE INDEX IF NOT EXISTS idx_jobs_location ON jobs(location);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at);
CREATE INDEX IF NOT EXISTS idx_jobs_is_active ON jobs(is_active);
"""

SCHEMA_VERSION = 1


class JobDatabase:
    """SQLite database for storing job postings and match results."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self):
        """Initialize database schema."""
        with self._get_conn() as conn:
            conn.executescript(SCHEMA)
            # Check/create schema version table
            conn.execute("""
                CREATE TABLE IF NOT EXISTS schema_version (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                )
            """)
            # Insert version if not exists
            conn.execute("""
                INSERT OR IGNORE INTO schema_version (version, applied_at)
                VALUES (?, ?)
            """, (SCHEMA_VERSION, datetime.now().isoformat()))

            # Migration: add applied and applied_at columns if they don't exist
            self._run_migrations(conn)

            conn.commit()

    def _run_migrations(self, conn):
        """Run database migrations."""
        # Check if applied column exists
        cursor = conn.execute("PRAGMA table_info(jobs)")
        columns = [row[1] for row in cursor.fetchall()]

        if "applied" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN applied INTEGER DEFAULT 0")
            logger.info("Added 'applied' column to jobs table")

        if "applied_at" not in columns:
            conn.execute("ALTER TABLE jobs ADD COLUMN applied_at TEXT")
            logger.info("Added 'applied_at' column to jobs table")

    @contextmanager
    def _get_conn(self):
        """Get database connection with row factory."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def upsert_job(self, job: JobPosting, match_result: MatchResult | None = None) -> bool:
        """
        Insert or update a job.
        Returns True if newly inserted, False if updated.
        """
        now = datetime.now().isoformat()
        posted = job.posted_date.isoformat() if job.posted_date else None

        matched_skills = json.dumps(match_result.matched_skills) if match_result else "[]"
        missing_skills = json.dumps(match_result.missing_skills) if match_result else "[]"
        matched_categories = json.dumps(match_result.matched_categories) if match_result else "{}"
        category_scores = json.dumps(match_result.category_scores) if match_result else "{}"
        match_score = match_result.score if match_result else None

        with self._get_conn() as conn:
            # Check if exists
            cursor = conn.execute(
                "SELECT id, first_seen_at FROM jobs WHERE source = ? AND source_id = ?",
                (job.source, job.source_id)
            )
            existing = cursor.fetchone()

            if existing:
                # Update - preserve applied status
                conn.execute("""
                    UPDATE jobs SET
                        title = ?, company = ?, location = ?, description = ?,
                        apply_url = ?, posted_date = ?, salary_min = ?, salary_max = ?,
                        salary_currency = ?, job_type = ?, experience_min_years = ?,
                        experience_max_years = ?, is_remote = ?, match_score = ?,
                        matched_skills = ?, missing_skills = ?, matched_categories = ?,
                        category_scores = ?, last_seen_at = ?, is_active = 1
                    WHERE source = ? AND source_id = ?
                """, (
                    job.title, job.company, job.location, job.description,
                    job.apply_url, posted, job.salary_min, job.salary_max,
                    job.salary_currency, job.job_type, job.experience_min_years,
                    job.experience_max_years, int(job.is_remote), match_score,
                    matched_skills, missing_skills, matched_categories,
                    category_scores, now, job.source, job.source_id
                ))
                conn.commit()
                return False
            else:
                # Insert
                conn.execute("""
                    INSERT INTO jobs (
                        source, source_id, title, company, location, description,
                        apply_url, posted_date, salary_min, salary_max,
                        salary_currency, job_type, experience_min_years,
                        experience_max_years, is_remote, match_score,
                        matched_skills, missing_skills, matched_categories,
                        category_scores, first_seen_at, last_seen_at, is_active
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """, (
                    job.source, job.source_id, job.title, job.company, job.location,
                    job.description, job.apply_url, posted, job.salary_min,
                    job.salary_max, job.salary_currency, job.job_type,
                    job.experience_min_years, job.experience_max_years,
                    int(job.is_remote), match_score, matched_skills,
                    missing_skills, matched_categories, category_scores,
                    now, now
                ))
                conn.commit()
                return True

    def get_job(self, source: str, source_id: str) -> dict[str, Any] | None:
        """Get a job by source and source_id."""
        with self._get_conn() as conn:
            cursor = conn.execute(
                "SELECT * FROM jobs WHERE source = ? AND source_id = ?",
                (source, source_id)
            )
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_recent_jobs(self, days: int = 7, min_score: float = 0, limit: int = 100) -> list[dict[str, Any]]:
        """Get recent jobs with optional score filter."""
        cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        # Use date comparison
        with self._get_conn() as conn:
            cursor = conn.execute("""
                SELECT * FROM jobs
                WHERE is_active = 1
                AND (posted_date IS NULL OR posted_date >= ?)
                AND (match_score IS NULL OR match_score >= ?)
                ORDER BY match_score DESC NULLS LAST, posted_date DESC NULLS LAST
                LIMIT ?
            """, (cutoff.isoformat(), min_score, limit))
            return [dict(row) for row in cursor.fetchall()]

    def get_all_active_jobs(self) -> list[dict[str, Any]]:
        """Get all active jobs."""
        with self._get_conn() as conn:
            cursor = conn.execute("SELECT * FROM jobs WHERE is_active = 1")
            return [dict(row) for row in cursor.fetchall()]

    def mark_inactive(self, source: str, source_id: str):
        """Mark a job as inactive."""
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE jobs SET is_active = 0 WHERE source = ? AND source_id = ?",
                (source, source_id)
            )
            conn.commit()

    def get_stats(self) -> dict[str, Any]:
        """Get database statistics."""
        with self._get_conn() as conn:
            total = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            active = conn.execute("SELECT COUNT(*) FROM jobs WHERE is_active = 1").fetchone()[0]
            with_score = conn.execute("SELECT COUNT(*) FROM jobs WHERE match_score IS NOT NULL").fetchone()[0]
            avg_score = conn.execute("SELECT AVG(match_score) FROM jobs WHERE match_score IS NOT NULL").fetchone()[0]
            sources = conn.execute("SELECT source, COUNT(*) FROM jobs GROUP BY source").fetchall()
            return {
                "total": total,
                "active": active,
                "with_score": with_score,
                "avg_score": round(avg_score, 2) if avg_score else 0,
                "by_source": {s: c for s, c in sources},
            }

    def mark_applied(self, source: str, source_id: str) -> bool:
        """Mark a job as applied. Returns True if job was found and updated."""
        now = datetime.now().isoformat()
        with self._get_conn() as conn:
            cursor = conn.execute(
                "UPDATE jobs SET applied = 1, applied_at = ? WHERE source = ? AND source_id = ?",
                (now, source, source_id)
            )
            conn.commit()
            return cursor.rowcount > 0

    def get_unapplied_jobs(self, min_score: float = 0) -> list[dict[str, Any]]:
        """Get active jobs that haven't been applied to yet."""
        with self._get_conn() as conn:
            cursor = conn.execute("""
                SELECT * FROM jobs
                WHERE is_active = 1 AND applied = 0 AND (match_score IS NULL OR match_score >= ?)
                ORDER BY match_score DESC NULLS LAST, posted_date DESC NULLS LAST
            """, (min_score,))
            return [dict(row) for row in cursor.fetchall()]

    def cleanup_old(self, days: int = 30):
        """Mark jobs older than days as inactive."""
        cutoff = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        from datetime import timedelta
        cutoff = (cutoff - timedelta(days=days)).isoformat()
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE jobs SET is_active = 0 WHERE posted_date IS NOT NULL AND posted_date < ?",
                (cutoff,)
            )
            conn.commit()

    def export_to_list(self, min_score: float = 0) -> list[dict[str, Any]]:
        """Export all jobs for reporting."""
        with self._get_conn() as conn:
            cursor = conn.execute("""
                SELECT * FROM jobs
                WHERE is_active = 1 AND (match_score IS NULL OR match_score >= ?)
                ORDER BY match_score DESC NULLS LAST, posted_date DESC NULLS LAST
            """, (min_score,))
            return [dict(row) for row in cursor.fetchall()]

    def get_applied_jobs(self) -> list[dict[str, Any]]:
        """Get all jobs marked as applied."""
        with self._get_conn() as conn:
            cursor = conn.execute("""
                SELECT * FROM jobs
                WHERE applied = 1
                ORDER BY applied_at DESC
            """)
            return [dict(row) for row in cursor.fetchall()]

    def get_unapplied_jobs_with_scores(self, min_score: float = 0) -> list[tuple[JobPosting, MatchResult]]:
        """Get active unapplied jobs with match results for export."""
        rows = self.get_unapplied_jobs(min_score)
        result = []
        for row in rows:
            # Parse posted_date (handle both date-only and datetime formats)
            posted_date = None
            if row["posted_date"]:
                try:
                    posted_date = date.fromisoformat(row["posted_date"])
                except ValueError:
                    # Handle datetime format like '2026-12-17T00:00:00'
                    posted_date = datetime.fromisoformat(row["posted_date"]).date()

            job = JobPosting(
                source=row["source"],
                source_id=row["source_id"],
                title=row["title"],
                company=row["company"],
                location=row["location"],
                description=row["description"],
                apply_url=row["apply_url"],
                posted_date=posted_date,
                salary_min=row["salary_min"],
                salary_max=row["salary_max"],
                salary_currency=row["salary_currency"],
                job_type=row["job_type"],
                experience_min_years=row["experience_min_years"],
                experience_max_years=row["experience_max_years"],
                is_remote=bool(row["is_remote"]),
            )
            match = MatchResult(
                score=row["match_score"] if row["match_score"] is not None else 0,
                matched_skills=json.loads(row["matched_skills"]) if row["matched_skills"] else [],
                missing_skills=json.loads(row["missing_skills"]) if row["missing_skills"] else [],
                matched_categories=json.loads(row["matched_categories"]) if row["matched_categories"] else {},
                category_scores=json.loads(row["category_scores"]) if row["category_scores"] else {},
            )
            result.append((job, match))
        return result