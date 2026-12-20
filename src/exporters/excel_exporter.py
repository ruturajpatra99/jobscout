"""Excel exporter for job results with formatting."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import ColorScaleRule

from src.sources.base import JobPosting
from src.scoring.matcher import MatchResult


class ExcelExporter:
    """Exports jobs to formatted Excel workbook."""

    def __init__(self, output_path: str | Path):
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def export(self, jobs: list[tuple[JobPosting, MatchResult]], title: str | None = None) -> Path:
        """Export jobs to Excel file with formatting."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Job Results"

        # Styles
        header_font = Font(bold=True, color="FFFFFF", size=11)
        header_fill = PatternFill(start_color="2F5496", end_color="2F5496", fill_type="solid")
        header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell_alignment = Alignment(vertical="top", wrap_text=True)
        hyperlink_font = Font(color="0563C1", underline="single")
        thin_border = Border(
            left=Side(style="thin"),
            right=Side(style="thin"),
            top=Side(style="thin"),
            bottom=Side(style="thin"),
        )

        # Title row
        if title:
            ws.merge_cells("A1:J1")
            ws["A1"] = title
            ws["A1"].font = Font(bold=True, size=14, color="2F5496")
            ws["A1"].alignment = Alignment(horizontal="center")
            start_row = 3
        else:
            ws.merge_cells("A1:J1")
            ws["A1"] = f"Job Search Results - {datetime.now().strftime('%Y-%m-%d %H:%M')}"
            ws["A1"].font = Font(bold=True, size=14, color="2F5496")
            ws["A1"].alignment = Alignment(horizontal="center")
            start_row = 3

        # Summary row
        ws.merge_cells(f"A{start_row}:J{start_row}")
        ws[f"A{start_row}"] = f"Total Jobs: {len(jobs)} | Generated: {datetime.now().isoformat()}"
        ws[f"A{start_row}"].font = Font(italic=True, size=10, color="666666")
        start_row += 2

        # Headers
        headers = [
            "#", "Posted Date", "Company", "Title", "Location",
            "Experience", "Match Score", "Matched Skills", "Missing Skills", "Apply Link"
        ]

        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(row=start_row, column=col_idx, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = thin_border

        # Data rows
        for row_idx, (job, match) in enumerate(jobs, start_row + 1):
            # #
            ws.cell(row=row_idx, column=1, value=row_idx - start_row).border = thin_border

            # Posted Date
            posted = job.posted_date.strftime("%Y-%m-%d") if job.posted_date else "N/A"
            ws.cell(row=row_idx, column=2, value=posted).border = thin_border

            # Company
            ws.cell(row=row_idx, column=3, value=job.company).border = thin_border

            # Title
            ws.cell(row=row_idx, column=4, value=job.title).border = thin_border

            # Location
            ws.cell(row=row_idx, column=5, value=job.location).border = thin_border

            # Experience
            exp_parts = []
            if job.experience_min_years is not None:
                exp_parts.append(f"{job.experience_min_years:.0f}+ years")
            if job.experience_max_years is not None:
                exp_parts.append(f"≤{job.experience_max_years:.0f} years")
            exp_str = " – ".join(exp_parts) if exp_parts else "Not specified"
            ws.cell(row=row_idx, column=6, value=exp_str).border = thin_border

            # Match Score
            score_cell = ws.cell(row=row_idx, column=7, value=round(match.score, 1) if match else None)
            score_cell.border = thin_border
            score_cell.alignment = Alignment(horizontal="center")

            # Matched Skills
            matched = ", ".join(match.matched_skills) if match and match.matched_skills else "—"
            ws.cell(row=row_idx, column=8, value=matched).border = thin_border

            # Missing Skills
            missing = ", ".join(match.missing_skills[:10]) if match and match.missing_skills else "—"
            if len(missing) > 200:
                missing = missing[:197] + "..."
            ws.cell(row=row_idx, column=9, value=missing).border = thin_border

            # Apply Link (hyperlink)
            if job.apply_url:
                link_cell = ws.cell(row=row_idx, column=10, value="Apply")
                link_cell.hyperlink = job.apply_url
                link_cell.font = hyperlink_font
                link_cell.border = thin_border
            else:
                ws.cell(row=row_idx, column=10, value="—").border = thin_border

            # Apply alignment to all cells in row
            for col_idx in range(1, 11):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.alignment = cell_alignment

        # Auto-fit columns
        self._autofit_columns(ws, max_width=50)

        # Conditional formatting on Match Score column (G)
        if len(jobs) > 0:
            score_range = f"G{start_row + 1}:G{start_row + len(jobs)}"
            ws.conditional_formatting.add(score_range, ColorScaleRule(
                start_type="min", start_color="FF0000",
                mid_type="percentile", mid_value=50, mid_color="FFFF00",
                end_type="max", end_color="00FF00"
            ))

        # Freeze panes
        ws.freeze_panes = f"A{start_row + 1}"

        # Auto filter
        ws.auto_filter.ref = f"A{start_row}:J{start_row + len(jobs)}"

        wb.save(self.output_path)
        return self.output_path

    def _autofit_columns(self, ws, max_width: int = 50):
        """Auto-fit column widths."""
        from openpyxl.cell import MergedCell
        from openpyxl.utils import get_column_letter

        for col_idx in range(1, ws.max_column + 1):
            max_length = 0
            col_letter = get_column_letter(col_idx)
            for row_idx in range(1, ws.max_row + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                # Skip merged cells
                if isinstance(cell, MergedCell):
                    continue
                try:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
                except Exception:
                    pass
            adjusted_width = min(max_length + 2, max_width)
            ws.column_dimensions[col_letter].width = adjusted_width