"""Creación y actualización deduplicada de Issues de regresión (#58, UMBRAL-0005).

Usa una huella determinista (``<!-- umbral-fingerprint: <hex16> -->``) incrustada en el cuerpo
del Issue para garantizar que dos fallos o regresiones idénticas produzcan un único Issue abierto
con comentarios de recurrencia, sin menciones automáticas a usuarios (``@`` neutralizado).

En GitHub Actions se comunica vía ``gh api`` usando ``GITHUB_TOKEN`` dentro de un job dedicado
con ``issues: write`` acotado.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal, Protocol, cast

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
    "main",
    "render_issue_body",
    "render_issue_title",
    "render_recurrence_comment",
    "report_regression",
    "sanitize_mentions",
]

FINGERPRINT_PREFIX: Final = "umbral-fingerprint:"
DEFAULT_LABELS: Final[tuple[str, ...]] = ("type:bug", "area:automation")
_MENTION_RE: Final = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))")
_GH_TIMEOUT_S: Final = 30.0

EventKind = Literal["failure", "regression"]
ActionType = Literal["created", "commented", "dry_run"]


def sanitize_mentions(text: str) -> str:
    """Neutraliza cualquier mención ``@usuario`` para impedir pings automáticos (#58)."""
    return _MENTION_RE.sub(r"[at]\1", text)


@dataclass(frozen=True, slots=True)
class RegressionEvent:
    """Evento normalizado de fallo o regresión detectado en un workflow automático."""

    workflow: str
    kind: EventKind
    experiment_id: str
    engine_name: str
    metric: str
    summary: str
    run_url: str
    commit_sha: str
    details: str = ""

    def __post_init__(self) -> None:
        if not self.workflow.strip():
            raise ValueError("workflow no puede estar vacío")
        if self.kind not in ("failure", "regression"):
            raise ValueError(f"kind no soportado: {self.kind!r}")
        if not self.experiment_id.strip():
            raise ValueError("experiment_id no puede estar vacío")
        if not self.metric.strip():
            raise ValueError("metric no puede estar vacío")
        if not self.summary.strip():
            raise ValueError("summary no puede estar vacío")


@dataclass(frozen=True, slots=True)
class ExistingIssue:
    """Vista mínima de un Issue abierto para búsqueda por huella."""

    number: int
    title: str
    body: str
    url: str = ""


@dataclass(frozen=True, slots=True)
class RegressionAction:
    """Resultado de :func:`report_regression`."""

    action: ActionType
    fingerprint: str
    issue_number: int | None
    issue_url: str
    title: str
    body: str


class GitHubIssueClient(Protocol):
    """Puerto mínimo sobre la API de Issues de GitHub (implementado con ``gh api`` o en memoria)."""

    def list_open_issues(self, labels: Sequence[str]) -> Sequence[ExistingIssue]: ...

    def create_issue(self, title: str, body: str, labels: Sequence[str]) -> ExistingIssue: ...

    def comment_issue(self, issue_number: int, body: str) -> str: ...


def compute_fingerprint(event: RegressionEvent) -> str:
    """Huella SHA-256 determinista (16 hex) sobre la identidad del fallo/regresión."""
    canonical = json.dumps(
        {
            "workflow": event.workflow.strip(),
            "kind": event.kind,
            "experiment_id": event.experiment_id.strip(),
            "engine_name": event.engine_name.strip(),
            "metric": event.metric.strip(),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _fingerprint_marker(fingerprint: str) -> str:
    return f"<!-- {FINGERPRINT_PREFIX} {fingerprint} -->"


def render_issue_title(event: RegressionEvent) -> str:
    """Título conciso y determinista sin menciones a usuarios."""
    tag = "Regresión" if event.kind == "regression" else "Fallo"
    raw = (
        f"[{event.workflow}] {tag} en {event.experiment_id} "
        f"({event.engine_name or 'suite'} / {event.metric})"
    )
    return sanitize_mentions(raw)


def render_issue_body(event: RegressionEvent, fingerprint: str) -> str:
    """Cuerpo Markdown del Issue con marcador de huella para deduplicación."""
    lines = [
        _fingerprint_marker(fingerprint),
        "",
        f"## Detección automática en `{sanitize_mentions(event.workflow)}`",
        "",
        f"- **Tipo:** `{event.kind}`",
        f"- **Experimento:** `{sanitize_mentions(event.experiment_id)}`",
        f"- **Motor:** `{sanitize_mentions(event.engine_name or '-')}`",
        f"- **Métrica:** `{sanitize_mentions(event.metric)}`",
        f"- **Commit:** `{sanitize_mentions(event.commit_sha[:12] or '-')}`",
        f"- **Ejecución:** {sanitize_mentions(event.run_url or '-')}",
        f"- **Huella:** `{fingerprint}`",
        "",
        "### Resumen",
        "",
        sanitize_mentions(event.summary.strip()),
    ]
    if event.details.strip():
        lines.extend(["", "### Detalles", "", sanitize_mentions(event.details.strip())])
    lines.append("")
    return "\n".join(lines)


def render_recurrence_comment(event: RegressionEvent, fingerprint: str) -> str:
    """Comentario de recurrencia añadido al Issue abierto con la misma huella."""
    lines = [
        _fingerprint_marker(fingerprint),
        "",
        f"### Recurrencia detectada en `{sanitize_mentions(event.workflow)}`",
        "",
        f"- **Commit:** `{sanitize_mentions(event.commit_sha[:12] or '-')}`",
        f"- **Ejecución:** {sanitize_mentions(event.run_url or '-')}",
        f"- **Resumen:** {sanitize_mentions(event.summary.strip())}",
    ]
    if event.details.strip():
        lines.extend(["", sanitize_mentions(event.details.strip())])
    lines.append("")
    return "\n".join(lines)


def report_regression(
    event: RegressionEvent,
    client: GitHubIssueClient,
    *,
    labels: Sequence[str] = DEFAULT_LABELS,
) -> RegressionAction:
    """Abre un Issue nuevo o añade un comentario de recurrencia si la huella ya está abierta."""
    fp = compute_fingerprint(event)
    marker = _fingerprint_marker(fp)
    title = render_issue_title(event)

    for issue in client.list_open_issues(labels):
        if marker in issue.body:
            comment = render_recurrence_comment(event, fp)
            url = client.comment_issue(issue.number, comment)
            return RegressionAction(
                action="commented",
                fingerprint=fp,
                issue_number=issue.number,
                issue_url=url or issue.url,
                title=issue.title,
                body=comment,
            )

    body = render_issue_body(event, fp)
    created = client.create_issue(title, body, labels)
    return RegressionAction(
        action="created",
        fingerprint=fp,
        issue_number=created.number,
        issue_url=created.url,
        title=created.title,
        body=body,
    )


class InMemoryIssueClient:
    """Doble determinista en memoria de :class:`GitHubIssueClient` para pruebas unitarias."""

    def __init__(self) -> None:
        self.issues: list[ExistingIssue] = []
        self.comments: dict[int, list[str]] = {}

    def list_open_issues(self, labels: Sequence[str]) -> Sequence[ExistingIssue]:
        del labels
        return tuple(self.issues)

    def create_issue(self, title: str, body: str, labels: Sequence[str]) -> ExistingIssue:
        del labels
        num = len(self.issues) + 1
        issue = ExistingIssue(number=num, title=title, body=body, url=f"memory://issues/{num}")
        self.issues.append(issue)
        self.comments[num] = []
        return issue

    def comment_issue(self, issue_number: int, body: str) -> str:
        self.comments.setdefault(issue_number, []).append(body)
        return f"memory://issues/{issue_number}#comment-{len(self.comments[issue_number])}"


class GhCliIssueClient:
    """Adaptador sobre ``gh api`` usando ``GITHUB_TOKEN`` / ``GH_TOKEN`` del entorno."""

    def __init__(self, repository: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError(f"repositorio inválido: {repository!r}")
        self._repo = repository

    def _run_gh(self, args: Sequence[str], payload: Mapping[str, object] | None = None) -> object:
        cmd = ["gh", "api", *args]
        stdin_text = None if payload is None else json.dumps(payload, ensure_ascii=False)
        proc = subprocess.run(  # noqa: S603 - invocación fija de gh api con argumentos validados
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=_GH_TIMEOUT_S,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"gh api falló (código {proc.returncode}): {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def list_open_issues(self, labels: Sequence[str]) -> Sequence[ExistingIssue]:
        label_param = ",".join(labels)
        endpoint = f"repos/{self._repo}/issues?state=open&per_page=100"
        if label_param:
            endpoint += f"&labels={label_param}"
        raw = self._run_gh([endpoint])
        if not isinstance(raw, list):
            return ()
        items = cast("list[Mapping[str, object]]", raw)
        results: list[ExistingIssue] = []
        for item in items:
            if "pull_request" in item:
                continue
            num = item.get("number")
            if isinstance(num, int):
                results.append(
                    ExistingIssue(
                        number=num,
                        title=str(item.get("title", "")),
                        body=str(item.get("body") or ""),
                        url=str(item.get("html_url", "")),
                    )
                )
        return tuple(results)

    def create_issue(self, title: str, body: str, labels: Sequence[str]) -> ExistingIssue:
        raw = self._run_gh(
            ["--method", "POST", f"repos/{self._repo}/issues", "--input", "-"],
            payload={"title": title, "body": body, "labels": list(labels)},
        )
        data = cast("Mapping[str, object]", raw)
        num = data.get("number")
        if not isinstance(num, int):
            raise RuntimeError("gh api no devolvió número de Issue al crearlo")
        return ExistingIssue(
            number=num,
            title=str(data.get("title", title)),
            body=str(data.get("body", body)),
            url=str(data.get("html_url", "")),
        )

    def comment_issue(self, issue_number: int, body: str) -> str:
        raw = self._run_gh(
            [
                "--method",
                "POST",
                f"repos/{self._repo}/issues/{issue_number}/comments",
                "--input",
                "-",
            ],
            payload={"body": body},
        )
        data = cast("Mapping[str, object]", raw)
        return str(data.get("html_url", ""))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="report_regression",
        description="Abre o actualiza un Issue deduplicado por huella en GitHub (#58).",
    )
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--kind", choices=("failure", "regression"), default="failure")
    parser.add_argument("--experiment", default="suite")
    parser.add_argument("--engine", default="reference")
    parser.add_argument("--metric", default="exit_status")
    parser.add_argument("--summary", required=True)
    parser.add_argument("--details", default="")
    parser.add_argument("--run-url", default="")
    parser.add_argument("--commit", default="")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI para reportar una regresión o fallo desde ``report-regression.yml``."""
    args = _build_parser().parse_args(argv)
    event = RegressionEvent(
        workflow=args.workflow,
        kind=args.kind,
        experiment_id=args.experiment,
        engine_name=args.engine,
        metric=args.metric,
        summary=args.summary,
        run_url=args.run_url,
        commit_sha=args.commit,
        details=args.details,
    )
    if args.dry_run:
        fp = compute_fingerprint(event)
        action = RegressionAction(
            action="dry_run",
            fingerprint=fp,
            issue_number=None,
            issue_url="",
            title=render_issue_title(event),
            body=render_issue_body(event, fp),
        )
    else:
        repo = args.repo or os.environ.get("GITHUB_REPOSITORY", "")
        action = report_regression(event, GhCliIssueClient(repo))

    print(
        json.dumps(
            {
                "action": action.action,
                "fingerprint": action.fingerprint,
                "issue_number": action.issue_number,
                "issue_url": action.issue_url,
                "title": action.title,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
