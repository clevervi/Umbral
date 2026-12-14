"""Utilidades de automatización controlada de UMBRAL (#58, UMBRAL-0005, UMBRAL-0007)."""

from umbral.automation.issues import (
    DEFAULT_LABELS,
    FINGERPRINT_PREFIX,
    ExistingIssue,
    GhCliIssueClient,
    GitHubIssueClient,
    InMemoryIssueClient,
    RegressionAction,
    RegressionEvent,
    compute_fingerprint,
    render_issue_body,
    render_issue_title,
    render_recurrence_comment,
    report_regression,
    sanitize_mentions,
)

__all__ = [
    "DEFAULT_LABELS",
    "FINGERPRINT_PREFIX",
    "ExistingIssue",
    "GhCliIssueClient",
    "GitHubIssueClient",
    "InMemoryIssueClient",
    "RegressionAction",
    "RegressionEvent",
    "compute_fingerprint",
    "render_issue_body",
    "render_issue_title",
    "render_recurrence_comment",
    "report_regression",
    "sanitize_mentions",
]
