#!/usr/bin/env python3
"""Main pipeline orchestrator for daily job search."""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from src.config import Config, SkillCategory
from src.sources.manager import SourceManager
from src.filters.manager import FilterManager
from src.scoring.matcher import SkillMatcher
from src.storage.database import JobDatabase
from src.exporters.markdown_exporter import MarkdownExporter
from src.exporters.excel_exporter import ExcelExporter
from src.exporters.csv_exporter import CSVExporter
from src.resume_parser import ResumeParser


def setup_logging(level: str = "INFO", log_file: Path | None = None) -> logging.Logger:
    """Configure logging."""
    logger = logging.getLogger("job_search")
    logger.setLevel(getattr(logging, level.upper()))

    # Clear existing handlers
    logger.handlers.clear()

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(getattr(logging, level.upper()))
    console_format = logging.Formatter("%(asctime)s | %(levelname)-8s | %(message)s", "%H:%M:%S")
    console_handler.setFormatter(console_format)
    logger.addHandler(console_handler)

    # File handler
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_format = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
        file_handler.setFormatter(file_format)
        logger.addHandler(file_handler)

    return logger


class JobSearchPipeline:
    """Orchestrates the complete job search pipeline."""

    def __init__(self, config_path: str = "config.yaml", resume_path: str | None = None, logger: logging.Logger | None = None):
        self.config_path = str(config_path)
        self.config = Config.load(config_path)
        self.logger = logger or logging.getLogger("job_search")
        self.stats = {}

        if resume_path:
            self.logger.info(f"Parsing resume: {resume_path}")
            parser = ResumeParser(resume_path)

            # Extract skills from resume that are in our config
            all_known_skills = []
            for category in self.config.skills.categories.values():
                all_known_skills.extend(category.skills)

            found_skills = parser.extract_skills(all_known_skills)
            if found_skills:
                self.logger.info(f"Found {len(found_skills)} matching skills in resume: {', '.join(found_skills)}")
                # Create a temporary category for resume skills with high weight
                self.config.skills.categories["resume_skills"] = SkillCategory(
                    skills=found_skills,
                    weight=5  # Higher weight for skills actually on resume
                )

            # Estimate experience if not explicitly set in config or if user wants auto-detection
            detected_months = parser.estimate_experience_months()
            if detected_months > 0:
                self.logger.info(f"Detected {detected_months // 12} years of experience from resume")
                # We could override config here, but let's stick to config if it's explicitly set to something else
                # Or maybe provide a way to override it. For now, let's just log it.


    def run(self, dry_run: bool = False) -> dict[str, Any]:
        """Execute the full pipeline."""
        self.logger.info("=" * 60)
        self.logger.info("Starting Job Search Pipeline")
        self.logger.info("=" * 60)

        start_time = datetime.now()

        # Initialize components
        self.logger.info("Initializing components...")
        source_manager = SourceManager(self.config)
        filter_manager = FilterManager(self.config)
        matcher = SkillMatcher(self.config)
        db = JobDatabase(self.config.output.db_path)

        # Step 1: Fetch jobs from all sources
        self.logger.info("Step 1/5: Fetching jobs from sources...")
        all_jobs = source_manager.fetch_all()
        self.stats["fetched"] = len(all_jobs)
        self.logger.info(f"Fetched {len(all_jobs)} total jobs from all sources")

        if not all_jobs:
            self.logger.warning("No jobs fetched. Exiting.")
            return self._finalize_stats(start_time)

        # Step 2: Apply filters
        self.logger.info("Step 2/5: Applying filters...")
        filtered_jobs, filter_stats = filter_manager.process(all_jobs)
        self.stats.update(filter_stats)
        self.logger.info(f"After filters: {len(filtered_jobs)} jobs")

        # Step 3: Score jobs
        self.logger.info("Step 3/5: Scoring jobs against your skills...")
        scored_jobs = []
        for job in filtered_jobs:
            match_result = matcher.match(job)
            if match_result:
                scored_jobs.append((job, match_result))

        scored_jobs.sort(key=lambda x: x[1].score, reverse=True)
        self.stats["scored"] = len(scored_jobs)
        self.logger.info(f"Scored {len(scored_jobs)} jobs")

        # Step 4: Save to database (upsert)
        self.logger.info("Step 4/5: Saving to database...")
        new_jobs = 0
        updated_jobs = 0
        for job, match in scored_jobs:
            is_new = db.upsert_job(job, match)
            if is_new:
                new_jobs += 1
            else:
                updated_jobs += 1

        self.stats["new_jobs"] = new_jobs
        self.stats["updated_jobs"] = updated_jobs
        self.logger.info(f"Saved: {new_jobs} new, {updated_jobs} updated")

        # Step 5: Export results (only unapplied jobs)
        self.logger.info("Step 5/5: Exporting results...")
        if not dry_run:
            # Get unapplied jobs from database for export
            export_jobs = db.get_unapplied_jobs_with_scores()
            self.stats["exported"] = len(export_jobs)
            self.logger.info(f"Exporting {len(export_jobs)} unapplied jobs")
            # Debug: print what we're exporting
            for job, match in export_jobs:
                self.logger.debug(f"  Export: {job.source}:{job.source_id} - {job.title} (score={match.score})")
            self._export_results(export_jobs, db)
        else:
            self.logger.info("DRY RUN: Skipping exports")

        return self._finalize_stats(start_time)

    def _export_results(self, scored_jobs: list[tuple], db: JobDatabase):
        """Export results to all formats."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_dir = Path(self.config.output.directory)

        # Markdown
        md_path = output_dir / f"jobs_{timestamp}.md"
        md_exporter = MarkdownExporter(md_path)
        md_exporter.export(scored_jobs)
        self.logger.info(f"Markdown: {md_path}")

        # Excel
        xlsx_path = output_dir / f"jobs_{timestamp}.xlsx"
        xlsx_exporter = ExcelExporter(xlsx_path)
        xlsx_exporter.export(scored_jobs)
        self.logger.info(f"Excel: {xlsx_path}")

        # CSV
        csv_path = output_dir / f"jobs_{timestamp}.csv"
        csv_exporter = CSVExporter(csv_path)
        csv_exporter.export(scored_jobs)
        self.logger.info(f"CSV: {csv_path}")

        # Also export latest symlinks (latest.md, latest.xlsx, latest.csv)
        import os
        for ext in [".md", ".xlsx", ".csv"]:
            latest = output_dir / f"latest{ext}"
            current = output_dir / f"jobs_{timestamp}{ext}"
            try:
                if latest.exists() or latest.is_symlink():
                    latest.unlink()
                # On Windows, create a junction or use relative path
                latest.symlink_to(current.name)
            except OSError as e:
                # Windows may not support symlinks without Developer Mode
                self.logger.debug(f"Could not create symlink for {ext}: {e}")
                # Fallback: copy the file as latest
                import shutil
                try:
                    shutil.copy2(current, latest)
                    self.logger.debug(f"Created copy-as-latest for {ext}")
                except Exception as copy_err:
                    self.logger.debug(f"Could not create latest copy for {ext}: {copy_err}")

    def _finalize_stats(self, start_time: datetime) -> dict[str, Any]:
        """Finalize and return pipeline statistics."""
        elapsed = (datetime.now() - start_time).total_seconds()
        self.stats["duration_seconds"] = round(elapsed, 2)
        self.stats["completed_at"] = datetime.now().isoformat()

        self.logger.info("=" * 60)
        self.logger.info("Pipeline Complete")
        self.logger.info("=" * 60)
        for key, value in self.stats.items():
            self.logger.info(f"  {key}: {value}")

        return self.stats


def applied_db_path(config_path: str) -> str:
    """Database path from the same config the pipeline writes to."""
    return Config.load(config_path).output.db_path


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(description="Job Search Pipeline")
    parser.add_argument("--config", default="config.yaml", help="Path to config file")
    parser.add_argument("--dry-run", action="store_true", help="Run without exports or DB writes")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    parser.add_argument("--log-file", help="Path to log file")
    parser.add_argument("--mark-applied", nargs=2, metavar=("SOURCE", "SOURCE_ID"),
                        help="Mark a job as applied (source and source_id)")
    parser.add_argument("--list-applied", action="store_true", help="List all applied jobs")
    parser.add_argument("--resume", help="Path to resume file for skill extraction")
    args = parser.parse_args()

    log_file = Path(args.log_file) if args.log_file else None
    logger = setup_logging(args.log_level, log_file)

    try:
        # Handle special commands
        if args.mark_applied:
            db = JobDatabase(applied_db_path(args.config))
            source, source_id = args.mark_applied
            if db.mark_applied(source, source_id):
                logger.info(f"Marked {source}:{source_id} as applied")
            else:
                logger.warning(f"Job not found: {source}:{source_id}")
            sys.exit(0)

        if args.list_applied:
            db = JobDatabase(applied_db_path(args.config))
            applied = db.get_applied_jobs()
            if applied:
                logger.info("Applied jobs:")
                for job in applied:
                    logger.info(f"  {job['source']}:{job['source_id']} - {job['title']} (applied: {job['applied_at']})")
            else:
                logger.info("No applied jobs found")
            sys.exit(0)

        pipeline = JobSearchPipeline(args.config, resume_path=args.resume, logger=logger)
        stats = pipeline.run(dry_run=args.dry_run)

        # Exit codes: 1 means the run found nothing at all (a fetch problem worth
        # noticing). An empty backlog after filtering/score is a normal day, so 0.
        if stats.get("fetched", 0) == 0:
            logger.error("No jobs fetched from any source - check network or source config")
            sys.exit(1)

        if stats.get("scored", 0) == 0:
            logger.warning("Fetched jobs, but none passed the filters and scoring")

        logger.info("Pipeline completed successfully")
        sys.exit(0)

    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()