"""CSV exporter for job results."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any
import csv

from src.sources.base import JobPosting
from src.scoring.matcher import MatchResult


class CSVExporter:
    """Exports jobs to CSV file."""

    def __init__(self, output_path: str | Path):
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, jobs: list[tuple[JobPosting, MatchResult]], title: str | None = None) -> Path:
        """Export jobs to CSV file."""
        with open(self.output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)

            # Optional title row
            if title:
                writer.writerow([title])
                writer.writerow([])

            # Metadata row
            writer.writerow([
                "Generated", datetime.now().isoformat(),
                "Total Jobs", len(jobs)
            ])
            writer.writerow([])

            # Headers
            headers = [
                "Index", "Posted Date", "Company", "Title", "Location",
                "Experience Min (years)", "Experience Max (years)", "Experience Raw",
                "Match Score", "Matched Skills", "Missing Skills",
                "Source", "Source ID", "Apply URL", "Job URL", "Description"
            ]
            writer.writerow(headers)

            # Data rows
            for idx, (job, match) in enumerate(jobs, 1):
                exp_min = job.experience_min_years if job.experience_min_years is not None else ""
                exp_max = job.experience_max_years if job.experience_max_years is not None else ""

                matched = "; ".join(match.matched_skills) if match and match.matched_skills else ""
                missing = "; ".join(match.missing_skills) if match and match.missing_skills else ""

                posted = job.posted_date.strftime("%Y-%m-%d") if job.posted_date else ""

                writer.writerow([
                    idx,
                    posted,
                    job.company,
                    job.title,
                    job.location,
                    exp_min,
                    exp_max,
                    "",  # experience_raw not available
                    round(match.score, 1) if match else "",
                    matched,
                    missing,
                    job.source,
                    job.source_id or "",
                    job.apply_url or "",
                    job.apply_url or "",  # job_url same as apply_url
                    job.description[:500] if job.description else ""  # Truncate description
                ])

        return self.output_path