"""Markdown exporter for job results."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from src.sources.base import JobPosting
from src.scoring.matcher import MatchResult


class MarkdownExporter:
    """Exports jobs to Markdown table format."""

    def __init__(self, output_path: str | Path):
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, jobs: list[tuple[JobPosting, MatchResult]], title: str | None = None) -> Path:
        """Export jobs to Markdown file."""
        lines = []

        # Header
        if title:
            lines.append(f"# {title}\n")
        else:
            lines.append(f"# Job Search Results - {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")

        lines.append(f"**Total Jobs:** {len(jobs)}  ")
        lines.append(f"**Generated:** {datetime.now().isoformat()}  \n")

        if not jobs:
            lines.append("No matching jobs found.\n")
            self._write(lines)
            return self.output_path

        # Table header
        lines.append("| # | Posted | Company | Title | Location | Exp | Score | Matched Skills | Apply |")
        lines.append("|---|--------|---------|-------|----------|-----|-------|----------------|-------|")

        for idx, (job, match) in enumerate(jobs, 1):
            posted = job.posted_date.strftime("%Y-%m-%d") if job.posted_date else "N/A"
            company = self._escape(job.company)
            title_esc = self._escape(job.title)
            location = self._escape(job.location)

            # Experience
            exp_parts = []
            if job.experience_min_years is not None:
                exp_parts.append(f"{job.experience_min_years:.0f}+")
            if job.experience_max_years is not None:
                exp_parts.append(f"≤{job.experience_max_years:.0f}")
            exp_str = "–".join(exp_parts) if exp_parts else "N/A"

            score = f"{match.score:.1f}" if match else "N/A"
            matched = ", ".join(match.matched_skills[:5]) if match and match.matched_skills else "—"
            if len(matched) > 60:
                matched = matched[:57] + "..."

            apply_link = f"[Apply]({job.apply_url})" if job.apply_url else "—"

            lines.append(f"| {idx} | {posted} | {company} | {title_esc} | {location} | {exp_str} | {score} | {matched} | {apply_link} |")

        self._write(lines)
        return self.output_path

    def _escape(self, text: str) -> str:
        """Escape pipe characters for Markdown table."""
        return text.replace("|", "\\|") if text else "—"

    def _write(self, lines: list[str]):
        """Write lines to file."""
        with open(self.output_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))