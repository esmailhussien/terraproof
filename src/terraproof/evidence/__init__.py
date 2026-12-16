"""Evidence grading and reports."""

from terraproof.evidence.grade import ADVISORY, CHECKS_PASSED, DECISION, EXIT_CODES, REVIEW, grade_for
from terraproof.evidence.html_report import render_html
from terraproof.evidence.report import build_report, input_record, render_markdown, to_json
from terraproof.evidence.sarif import lint_to_sarif, report_to_sarif, to_sarif_json

__all__ = [
    "ADVISORY",
    "CHECKS_PASSED",
    "DECISION",
    "EXIT_CODES",
    "REVIEW",
    "build_report",
    "grade_for",
    "input_record",
    "lint_to_sarif",
    "render_html",
    "render_markdown",
    "report_to_sarif",
    "to_json",
    "to_sarif_json",
]
