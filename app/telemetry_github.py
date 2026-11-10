"""Small, opt-in GitHub compare (deploy diff) read-only connector.

The adapter mirrors :mod:`app.telemetry_http` and :mod:`app.telemetry_loki` so
the demo keeps using deterministic fixtures.  A transport can be injected for
tests or an in-process HTTP client.  No network request is made while the
connector is disabled (the default).

The connector only ever reads: it exposes ``inspect`` and no mutation method.
The optional token is sent as a request header and is never copied into the
observation, its metadata, its detail payload, or any error message.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from app.telemetry import TelemetryObservation

DEFAULT_BASE_URL = "https://api.github.com"
SAMPLE_COMMIT_LIMIT = 3
MESSAGE_LIMIT = 120


def _text(value: Any) -> str | None:
    """Return a stripped string or ``None`` for any non-string value."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _as_int(value: Any, default: int = 0) -> int:
    """Coerce a provider counter to ``int`` without ever raising."""
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _first_line(message: Any) -> str:
    """First non-blank line of a commit message, truncated for the detail payload."""
    if not isinstance(message, str):
        return ""
    for line in message.splitlines():
        if line.strip():
            return line.strip()[:MESSAGE_LIMIT]
    return ""


def _sha(value: Any) -> str | None:
    """Read a commit sha from either a raw string or an ``{"sha": ...}`` object."""
    if isinstance(value, dict):
        return _text(value.get("sha"))
    return _text(value)


def _commit_summary(commit: Any) -> dict[str, Any] | None:
    """Reduce one compare entry to deterministic, token-free fields."""
    if not isinstance(commit, dict):
        return None
    sha = _text(commit.get("sha"))
    if not sha:
        return None
    body = commit.get("commit")
    body = body if isinstance(body, dict) else {}
    author = body.get("author")
    author = author if isinstance(author, dict) else {}
    return {
        "sha": sha[:7],
        "message": _first_line(body.get("message")),
        "date": _text(author.get("date")),
    }


def _file_summary(entry: Any) -> dict[str, Any] | None:
    """Reduce one compare file entry to deterministic, token-free fields."""
    if not isinstance(entry, dict):
        return None
    filename = _text(entry.get("filename"))
    if not filename:
        return None
    return {
        "filename": filename,
        "status": _text(entry.get("status")) or "unknown",
        "additions": _as_int(entry.get("additions")),
        "deletions": _as_int(entry.get("deletions")),
    }


class GitHubDeployDiffConnector:
    """Read one GitHub compare response as a single deploy observation.

    Only ``inspect`` is exposed.  The connector sends one GET request to
    ``/repos/{repo}/compare/{base}...{head}`` and folds the commit and file
    lists into one observation so a large diff cannot flood the evidence chain.
    ``repo``, ``base_ref``, and ``head_ref`` may be supplied per incident; the
    values given to the constructor are the fallback.  ``transport`` is useful
    for deterministic tests, while ``enabled=False`` keeps the default
    completely offline.
    """

    name = "github-http"

    def __init__(
        self,
        base_url: str,
        *,
        repo: str | None = None,
        base_ref: str | None = None,
        head_ref: str | None = None,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        enabled: bool = False,
        timeout: float = 5.0,
        max_files: int = 5,
    ) -> None:
        self.base_url = base_url.rstrip("/") or DEFAULT_BASE_URL
        self.repo = repo
        self.base_ref = base_ref
        self.head_ref = head_ref
        self.token = token
        self.transport = transport
        self.enabled = enabled
        self.timeout = timeout
        self.max_files = max(0, max_files)

    def inspect(self, incident: dict[str, Any]) -> Sequence[TelemetryObservation]:
        """Read the compare diff without changing repository state."""

        if not self.enabled:
            return []

        repo = _text(incident.get("repo")) or _text(self.repo)
        base_ref = _text(incident.get("base_ref")) or _text(self.base_ref)
        head_ref = _text(incident.get("head_ref")) or _text(self.head_ref)
        if not (repo and base_ref and head_ref):
            return []

        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        try:
            with httpx.Client(
                base_url=self.base_url,
                transport=self.transport,
                timeout=self.timeout,
            ) as client:
                # The token travels only in this header; the URL carries the refs.
                response = client.get(
                    f"/repos/{repo}/compare/{base_ref}...{head_ref}",
                    headers=headers,
                )
                response.raise_for_status()
                payload = response.json()
        except ValueError:
            # A malformed body degrades to "no evidence" instead of failing the run.
            return []

        if not isinstance(payload, dict):
            return []
        status = _text(payload.get("status"))
        if not status:
            # GitHub error envelopes (``{"message": ...}``) carry no compare state.
            return []

        commits = payload.get("commits")
        commits = commits if isinstance(commits, list) else []
        files = payload.get("files")
        files = files if isinstance(files, list) else []

        total_commits = _as_int(payload.get("total_commits"), len(commits))
        ahead_by = _as_int(payload.get("ahead_by"))
        behind_by = _as_int(payload.get("behind_by"))

        base_sha = _sha(payload.get("base_commit")) or _text(payload.get("base_sha"))
        head_sha = _sha(payload.get("head_commit")) or _text(payload.get("head_sha"))
        if head_sha is None and commits:
            head_sha = _sha(commits[-1])

        summaries = [_commit_summary(item) for item in commits]
        recent_commits = [item for item in summaries if item is not None][-SAMPLE_COMMIT_LIMIT:]
        file_summaries = [_file_summary(item) for item in files]
        file_summaries = [item for item in file_summaries if item is not None]
        file_count = len(files)
        selected_files = file_summaries[: self.max_files]

        detail = json.dumps(
            {
                "repo": repo,
                # Fall back to the refs when the provider omits commit objects.
                "base_sha": base_sha or base_ref,
                "head_sha": head_sha or head_ref,
                "status": status,
                "ahead_by": ahead_by,
                "behind_by": behind_by,
                "total_commits": total_commits,
                "commits": recent_commits,
                "files": selected_files,
                "truncated_files": len(file_summaries) > len(selected_files),
            },
            sort_keys=True,
            separators=(",", ":"),
        )

        return [
            TelemetryObservation(
                source="deploys",
                claim=(
                    f"GitHub compare returned {total_commits} commit(s) "
                    f"affecting {file_count} file(s) for {repo}"
                ),
                detail=detail,
                confidence=0.88,
                metadata={
                    "connector": self.name,
                    "access": "read-only",
                    "provider": "github",
                    "repo": repo,
                    "base_ref": base_ref,
                    "head_ref": head_ref,
                    "commit_count": total_commits,
                    "file_count": file_count,
                    "base_sha": base_sha,
                    "head_sha": head_sha,
                },
            )
        ]
