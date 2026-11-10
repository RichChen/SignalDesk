import json

import httpx

from app.telemetry import DemoTelemetry, ReadOnlyTelemetry
from app.telemetry_github import GitHubDeployDiffConnector
from app.telemetry_http import telemetry_from_settings

BASE_SHA = "a" * 40
FIRST_SHA = "b" * 40
HEAD_SHA = "c" * 40


def _compare_payload():
    return {
        "status": "ahead",
        "ahead_by": 2,
        "behind_by": 0,
        "total_commits": 2,
        "base_commit": {"sha": BASE_SHA},
        "commits": [
            {
                "sha": FIRST_SHA,
                "commit": {
                    "message": "fix: raise template timeout\n\nLonger explanation body.",
                    "author": {"date": "2026-11-07T10:00:00Z"},
                },
            },
            {
                "sha": HEAD_SHA,
                "commit": {
                    "message": "chore: bump template-renderer",
                    "author": {"date": "2026-11-07T11:30:00Z"},
                },
            },
        ],
        "files": [
            {"filename": "app/template.py", "status": "modified", "additions": 12, "deletions": 3, "changes": 15},
            {"filename": "app/timeout.py", "status": "added", "additions": 40, "deletions": 0, "changes": 40},
        ],
    }


def _connector(handler, **overrides):
    options = {
        "repo": "acme/notification-api",
        "base_ref": "v2026.11.07.2",
        "head_ref": "v2026.11.07.3",
        "transport": httpx.MockTransport(handler),
        "enabled": True,
    }
    options.update(overrides)
    return GitHubDeployDiffConnector("https://api.github.test", **options)


def test_github_connector_is_offline_by_default():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        raise AssertionError("disabled connector attempted an HTTP request")

    connector = GitHubDeployDiffConnector(
        "https://api.github.test",
        repo="acme/notification-api",
        base_ref="main",
        head_ref="release",
        transport=httpx.MockTransport(handler),
    )

    assert connector.inspect({"service": "notification-api"}) == []
    assert connector.inspect({"repo": "acme/notification-api", "base_ref": "main", "head_ref": "x"}) == []
    assert len(calls) == 0


def test_github_connector_returns_one_deploy_observation():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_compare_payload())

    connector = _connector(handler)

    observations = connector.inspect({"service": "notification-api"})

    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].url.path == "/repos/acme/notification-api/compare/v2026.11.07.2...v2026.11.07.3"
    assert "Authorization" not in requests[0].headers

    assert len(observations) == 1
    observation = observations[0]
    assert observation.source == "deploys"
    assert observation.claim == (
        "GitHub compare returned 2 commit(s) affecting 2 file(s) for acme/notification-api"
    )
    assert observation.confidence == 0.88
    metadata = observation.metadata
    assert metadata["connector"] == "github-http"
    assert metadata["access"] == "read-only"
    assert metadata["provider"] == "github"
    assert metadata["repo"] == "acme/notification-api"
    assert metadata["base_ref"] == "v2026.11.07.2"
    assert metadata["head_ref"] == "v2026.11.07.3"
    assert metadata["commit_count"] == 2
    assert metadata["file_count"] == 2
    assert metadata["base_sha"] == BASE_SHA
    assert metadata["head_sha"] == HEAD_SHA

    detail = json.loads(observation.detail)
    assert detail["repo"] == "acme/notification-api"
    assert detail["base_sha"] == BASE_SHA
    assert detail["head_sha"] == HEAD_SHA
    assert detail["status"] == "ahead"
    assert detail["ahead_by"] == 2
    assert detail["behind_by"] == 0
    assert detail["total_commits"] == 2
    assert [item["sha"] for item in detail["commits"]] == [FIRST_SHA[:7], HEAD_SHA[:7]]
    assert detail["commits"][0]["message"] == "fix: raise template timeout"
    assert detail["commits"][0]["date"] == "2026-11-07T10:00:00Z"
    assert detail["files"] == [
        {"filename": "app/template.py", "status": "modified", "additions": 12, "deletions": 3},
        {"filename": "app/timeout.py", "status": "added", "additions": 40, "deletions": 0},
    ]
    assert detail["truncated_files"] is False
    # The serialized detail must stay deterministic for the evidence hash chain.
    assert observation.detail == json.dumps(detail, sort_keys=True, separators=(",", ":"))


def test_github_connector_sends_token_only_as_a_header():
    token = "ghp_replay_secret_value"
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_compare_payload())

    connector = _connector(handler, token=token)

    observations = connector.inspect({"service": "notification-api"})

    assert len(requests) == 1
    assert requests[0].headers["Authorization"] == f"Bearer {token}"
    assert token not in str(requests[0].url)

    observation = observations[0]
    serialized = json.dumps(
        {
            "claim": observation.claim,
            "detail": observation.detail,
            "metadata": observation.metadata,
        },
        sort_keys=True,
    )
    assert token not in serialized
    assert token not in observation.claim
    assert token not in observation.detail


def test_github_connector_treats_identical_compare_as_evidence():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "identical",
                "ahead_by": 0,
                "behind_by": 0,
                "total_commits": 0,
                "commits": [],
                "files": [],
            },
        )

    connector = _connector(handler)

    observations = connector.inspect({"service": "notification-api"})

    assert len(observations) == 1
    observation = observations[0]
    assert observation.claim == (
        "GitHub compare returned 0 commit(s) affecting 0 file(s) for acme/notification-api"
    )
    assert observation.metadata["commit_count"] == 0
    assert observation.metadata["file_count"] == 0
    assert observation.metadata["base_sha"] is None
    assert observation.metadata["head_sha"] is None
    detail = json.loads(observation.detail)
    assert detail["status"] == "identical"
    assert detail["total_commits"] == 0
    assert detail["commits"] == []
    assert detail["files"] == []
    # Without commit objects the detail falls back to the configured refs.
    assert detail["base_sha"] == "v2026.11.07.2"
    assert detail["head_sha"] == "v2026.11.07.3"


def test_github_connector_requires_repo_base_and_head():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_compare_payload())

    connector = _connector(handler, repo=None, base_ref=None, head_ref=None)

    assert connector.inspect({"service": "notification-api"}) == []
    assert connector.inspect({"repo": "acme/notification-api", "base_ref": "main"}) == []
    assert calls == []

    # A partial incident falls back to the constructor values per field.
    observations = connector.inspect(
        {"repo": "acme/notification-api", "base_ref": "main", "head_ref": "release"}
    )
    assert len(calls) == 1
    assert calls[0].url.path == "/repos/acme/notification-api/compare/main...release"
    assert len(observations) == 1


def test_github_connector_prefers_incident_repo_and_refs():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_compare_payload())

    connector = _connector(handler)

    connector.inspect(
        {
            "service": "notification-api",
            "repo": "acme/other-service",
            "base_ref": "main",
            "head_ref": "feature/deploy",
        }
    )

    assert requests[0].url.path == "/repos/acme/other-service/compare/main...feature/deploy"


def test_github_connector_returns_empty_on_error_shapes():
    def error_envelope(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": "Not Found", "documentation_url": "https://docs"})

    def list_payload(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["unexpected"])

    def non_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>gateway</html>")

    assert _connector(error_envelope).inspect({"service": "notification-api"}) == []
    assert _connector(list_payload).inspect({"service": "notification-api"}) == []
    assert _connector(non_json).inspect({"service": "notification-api"}) == []


def test_github_connector_degrades_when_files_or_commits_are_not_lists():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "ahead",
                "ahead_by": "1",
                "behind_by": None,
                "total_commits": 1,
                "commits": "not-a-list",
                "files": {"filename": "app/x.py"},
            },
        )

    observations = _connector(handler).inspect({"service": "notification-api"})

    assert len(observations) == 1
    observation = observations[0]
    assert observation.metadata["commit_count"] == 1
    assert observation.metadata["file_count"] == 0
    detail = json.loads(observation.detail)
    assert detail["ahead_by"] == 1
    assert detail["behind_by"] == 0
    assert detail["commits"] == []
    assert detail["files"] == []


def test_github_connector_truncates_files_and_commits():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "ahead",
                "ahead_by": 5,
                "behind_by": 0,
                "total_commits": 5,
                "commits": [
                    {
                        "sha": f"{index}" * 40,
                        "commit": {"message": f"change {index}", "author": {"date": "2026-11-07T10:00:00Z"}},
                    }
                    for index in range(5)
                ],
                "files": [
                    {"filename": f"app/file{index}.py", "status": "modified", "additions": 1, "deletions": 1}
                    for index in range(4)
                ],
            },
        )

    observations = _connector(handler, max_files=2).inspect({"service": "notification-api"})

    observation = observations[0]
    assert observation.metadata["file_count"] == 4
    detail = json.loads(observation.detail)
    assert len(detail["files"]) == 2
    assert [item["filename"] for item in detail["files"]] == ["app/file0.py", "app/file1.py"]
    assert detail["truncated_files"] is True
    # Only the most recent commits are sampled, with truncated ids and messages.
    assert len(detail["commits"]) == 3
    assert [item["sha"] for item in detail["commits"]] == ["2222222", "3333333", "4444444"]
    assert all(len(item["sha"]) == 7 for item in detail["commits"])


def test_github_connector_truncates_long_commit_messages():
    long_message = "x" * 300

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "ahead",
                "ahead_by": 1,
                "behind_by": 0,
                "total_commits": 1,
                "commits": [
                    {
                        "sha": FIRST_SHA,
                        "commit": {"message": f"{long_message}\nsecond line", "author": {"date": "2026-11-07T10:00:00Z"}},
                    }
                ],
                "files": [],
            },
        )

    detail = json.loads(_connector(handler).inspect({"service": "notification-api"})[0].detail)
    assert detail["commits"][0]["message"] == long_message[:120]
    assert len(detail["commits"][0]["message"]) == 120


def test_read_only_telemetry_attaches_github_provenance():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_compare_payload())

    telemetry = ReadOnlyTelemetry([_connector(handler)])

    observations = telemetry.inspect({"service": "notification-api"})

    assert len(observations) == 1
    assert observations[0].source == "deploys"
    assert observations[0].metadata["connector"] == "github-http"
    assert observations[0].metadata["access"] == "read-only"
    assert observations[0].metadata["provider"] == "github"


def test_settings_without_github_keep_demo_telemetry_offline():
    class Settings:
        pass

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, DemoTelemetry)


def test_settings_with_only_github_compose_read_only_telemetry():
    class Settings:
        github_enabled = True
        github_repo = "acme/notification-api"
        github_base_ref = "main"
        github_head_ref = "release"
        github_token = "ghp_settings_secret"
        github_timeout_seconds = 2
        github_max_files = 9

    telemetry = telemetry_from_settings(Settings())

    assert isinstance(telemetry, ReadOnlyTelemetry)
    assert len(telemetry.connectors) == 2
    assert isinstance(telemetry.connectors[0], DemoTelemetry)
    connector = telemetry.connectors[1]
    assert connector.name == "github-http"
    assert connector.enabled is True
    assert connector.repo == "acme/notification-api"
    assert connector.base_ref == "main"
    assert connector.head_ref == "release"
    assert connector.base_url == "https://api.github.com"
    assert connector.timeout == 2
    assert connector.max_files == 9
    assert connector.token == "ghp_settings_secret"


def test_settings_with_incomplete_github_config_do_not_compose_connector():
    class MissingHead:
        github_enabled = True
        github_repo = "acme/notification-api"
        github_base_ref = "main"

    class MissingRepo:
        github_enabled = True
        github_base_ref = "main"
        github_head_ref = "release"

    class Disabled:
        github_enabled = False
        github_repo = "acme/notification-api"
        github_base_ref = "main"
        github_head_ref = "release"

    for settings in (MissingHead(), MissingRepo(), Disabled()):
        assert isinstance(telemetry_from_settings(settings), DemoTelemetry)
