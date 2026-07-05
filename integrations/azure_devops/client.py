"""
Azure DevOps REST Client.

Pure adapter. No business logic. No policy knowledge. No AI.
All methods raise httpx.HTTPStatusError on non-2xx responses.

Supports:
  - Pipeline definition management (AI_DevOps project)
  - Git operations (branch create, file commit, PR creation)
  - Build triggering and log retrieval (feedback loop)
  - Repository mirroring setup
"""
from __future__ import annotations
import base64
import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class BuildState(str, Enum):
    NONE         = "none"
    IN_PROGRESS  = "inProgress"
    COMPLETED    = "completed"
    CANCELLING   = "cancelling"
    POSTPONED    = "postponed"
    NOT_STARTED  = "notStarted"


class BuildResult(str, Enum):
    NONE      = "none"
    SUCCEEDED = "succeeded"
    PARTIAL   = "partiallySucceeded"
    FAILED    = "failed"
    CANCELLED = "cancelled"


@dataclass
class AzurePipeline:
    id: int
    name: str
    folder: str
    revision: int
    url: str


@dataclass
class AzurePipelineRun:
    id: int
    pipeline_id: int
    state: str
    result: str
    url: str


@dataclass
class AzureRepository:
    id: str
    name: str
    project: str
    default_branch: str
    remote_url: str


@dataclass
class AzurePullRequest:
    id: int
    title: str
    source_branch: str
    target_branch: str
    status: str
    url: str


@dataclass
class AzureCommit:
    id: str
    message: str
    url: str


class AzureDevOpsClient:
    """
    Azure DevOps REST API client (API version 7.0).

    Designed for the EAIP model where:
      - Pipeline definitions live in AI_DevOps project (DevOps collection)
      - Source code lives in dev team collections/projects
      - ai-devops branch is used for AI work-in-progress
      - PRs are raised: ai-devops → main in AI_DevOps mirrored repo
    """

    API_VERSION = "7.0"

    def __init__(
        self,
        organization_url: str,
        personal_access_token: str,
        timeout_seconds: int = 30,
    ) -> None:
        """
        Args:
            organization_url: e.g. https://dev.azure.com/my-org  OR
                              https://my-org.visualstudio.com/DefaultCollection
            personal_access_token: Azure DevOps PAT with appropriate scopes
        """
        self._org_url = organization_url.rstrip("/")
        encoded = base64.b64encode(f":{personal_access_token}".encode()).decode()
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={
                "Authorization": f"Basic {encoded}",
                "Content-Type": "application/json",
            },
        )

    # ------------------------------------------------------------------
    # Repositories
    # ------------------------------------------------------------------

    def get_repository(self, project: str, repo_name: str) -> AzureRepository | None:
        """Get a repository by name within a project. Returns None if not found."""
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}"
        response = self._client.get(url, params={"api-version": self.API_VERSION})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return self._to_repository(response.json(), project)

    def create_repository(self, project: str, repo_name: str) -> AzureRepository:
        """
        Create a new repository in a project.
        Used to create the mirrored repo in AI_DevOps when first encountered.
        """
        url = f"{self._org_url}/{project}/_apis/git/repositories"
        body = {"name": repo_name, "project": {"name": project}}
        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        logger.info("Created repository '%s' in project '%s'", repo_name, project)
        return self._to_repository(response.json(), project)

    def ensure_repository(self, project: str, repo_name: str) -> AzureRepository:
        """Get or create a repository. Idempotent."""
        existing = self.get_repository(project, repo_name)
        if existing:
            return existing
        return self.create_repository(project, repo_name)

    # ------------------------------------------------------------------
    # Branches
    # ------------------------------------------------------------------

    def get_branch(self, project: str, repo_name: str, branch_name: str) -> dict | None:
        """Get branch info. Returns None if not found."""
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/refs"
        response = self._client.get(
            url,
            params={"filter": f"heads/{branch_name}", "api-version": self.API_VERSION},
        )
        response.raise_for_status()
        values = response.json().get("value", [])
        return values[0] if values else None

    def create_branch(
        self,
        project: str,
        repo_name: str,
        new_branch: str,
        from_branch: str = "main",
    ) -> None:
        """
        Create a new branch from an existing one.
        Used to create 'ai-devops' from 'main' in the AI_DevOps mirrored repo.
        """
        # Get the commit SHA of the source branch
        source = self.get_branch(project, repo_name, from_branch)
        if not source:
            raise ValueError(f"Source branch '{from_branch}' not found in {project}/{repo_name}")

        source_sha = source["objectId"]
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/refs"
        body = [{
            "name": f"refs/heads/{new_branch}",
            "oldObjectId": "0000000000000000000000000000000000000000",
            "newObjectId": source_sha,
        }]
        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        logger.info("Created branch '%s' in %s/%s", new_branch, project, repo_name)

    def delete_branch(self, project: str, repo_name: str, branch_name: str) -> None:
        """Delete a branch. Called after ai-devops is merged to main."""
        branch = self.get_branch(project, repo_name, branch_name)
        if not branch:
            logger.warning("Branch '%s' not found — skipping delete", branch_name)
            return
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/refs"
        body = [{
            "name": f"refs/heads/{branch_name}",
            "oldObjectId": branch["objectId"],
            "newObjectId": "0000000000000000000000000000000000000000",
        }]
        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        logger.info("Deleted branch '%s' from %s/%s", branch_name, project, repo_name)

    # ------------------------------------------------------------------
    # File operations
    # ------------------------------------------------------------------

    def get_file_content(
        self,
        project: str,
        repo_name: str,
        file_path: str,
        branch: str = "main",
    ) -> str | None:
        """Get file content as string. Returns None if not found."""
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/items"
        response = self._client.get(
            url,
            params={
                "path": file_path,
                "versionDescriptor.version": branch,
                "versionDescriptor.versionType": "branch",
                "$format": "text",
                "api-version": self.API_VERSION,
            },
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.text

    def commit_files(
        self,
        project: str,
        repo_name: str,
        branch: str,
        files: dict[str, str],
        commit_message: str,
    ) -> AzureCommit:
        """
        Commit one or more files to a branch.

        Args:
            project: Azure DevOps project name
            repo_name: Repository name
            branch: Target branch (e.g. 'ai-devops')
            files: Dict of {file_path: file_content}
            commit_message: Git commit message
        """
        # Get current branch SHA for the push reference
        branch_info = self.get_branch(project, repo_name, branch)
        if not branch_info:
            raise ValueError(f"Branch '{branch}' not found in {project}/{repo_name}")
        old_sha = branch_info["objectId"]

        # Build change list — detect add vs edit per file
        changes = []
        for file_path, content in files.items():
            existing = self.get_file_content(project, repo_name, file_path, branch)
            change_type = "edit" if existing is not None else "add"
            changes.append({
                "changeType": change_type,
                "item": {"path": file_path},
                "newContent": {
                    "content": content,
                    "contentType": "rawtext",
                },
            })

        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/pushes"
        body = {
            "refUpdates": [{
                "name": f"refs/heads/{branch}",
                "oldObjectId": old_sha,
            }],
            "commits": [{
                "comment": commit_message,
                "changes": changes,
            }],
        }
        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        data = response.json()
        commits = data.get("commits", [{}])
        first = commits[0] if commits else {}
        logger.info(
            "Committed %d file(s) to %s/%s/%s: %s",
            len(files), project, repo_name, branch, commit_message,
        )
        return AzureCommit(
            id=first.get("commitId", ""),
            message=commit_message,
            url=first.get("url", ""),
        )

    # ------------------------------------------------------------------
    # Pull Requests
    # ------------------------------------------------------------------

    def create_pull_request(
        self,
        project: str,
        repo_name: str,
        source_branch: str,
        target_branch: str,
        title: str,
        description: str,
        auto_complete: bool = False,
    ) -> AzurePullRequest:
        """
        Open a PR in the AI_DevOps mirrored repo.
        Typically: source=ai-devops, target=main.
        """
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/pullrequests"
        body: dict[str, Any] = {
            "title": title,
            "description": description,
            "sourceRefName": f"refs/heads/{source_branch}",
            "targetRefName": f"refs/heads/{target_branch}",
        }
        if auto_complete:
            body["completionOptions"] = {"deleteSourceBranch": True, "mergeStrategy": "squash"}

        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        data = response.json()
        logger.info(
            "Created PR #%d: %s → %s in %s/%s",
            data["pullRequestId"], source_branch, target_branch, project, repo_name,
        )
        return AzurePullRequest(
            id=data["pullRequestId"],
            title=data["title"],
            source_branch=source_branch,
            target_branch=target_branch,
            status=data.get("status", "active"),
            url=data.get("url", ""),
        )

    def get_pull_request(self, project: str, repo_name: str, pr_id: int) -> AzurePullRequest:
        url = f"{self._org_url}/{project}/_apis/git/repositories/{repo_name}/pullrequests/{pr_id}"
        response = self._client.get(url, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        data = response.json()
        return AzurePullRequest(
            id=data["pullRequestId"],
            title=data["title"],
            source_branch=data["sourceRefName"].replace("refs/heads/", ""),
            target_branch=data["targetRefName"].replace("refs/heads/", ""),
            status=data.get("status", "active"),
            url=data.get("url", ""),
        )

    # ------------------------------------------------------------------
    # Pipeline definitions
    # ------------------------------------------------------------------

    def get_pipeline(self, project: str, name: str) -> AzurePipeline | None:
        url = f"{self._org_url}/{project}/_apis/pipelines"
        response = self._client.get(url, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        for p in response.json().get("value", []):
            if p["name"] == name:
                return self._to_pipeline(p)
        return None

    def create_pipeline(
        self,
        project: str,
        name: str,
        yaml_path: str,
        repo_id: str,
        branch: str = "ai-devops",
        folder: str = "\\",
    ) -> AzurePipeline:
        """
        Register a pipeline definition.
        The YAML file lives in the AI_DevOps mirrored repo on ai-devops branch initially.
        After PR merge it will reference main.
        """
        url = f"{self._org_url}/{project}/_apis/pipelines"
        body = {
            "name": name,
            "folder": folder,
            "configuration": {
                "type": "yaml",
                "path": yaml_path,
                "repository": {
                    "id": repo_id,
                    "type": "azureReposGit",
                    "defaultBranch": f"refs/heads/{branch}",
                },
            },
        }
        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        logger.info("Created pipeline definition: %s in %s", name, project)
        return self._to_pipeline(response.json())

    # ------------------------------------------------------------------
    # Build runs and logs (feedback loop)
    # ------------------------------------------------------------------

    def trigger_run(
        self,
        project: str,
        pipeline_id: int,
        branch: str = "ai-devops",
        variables: dict[str, str] | None = None,
    ) -> AzurePipelineRun:
        """Trigger a pipeline run against the ai-devops branch."""
        url = f"{self._org_url}/{project}/_apis/pipelines/{pipeline_id}/runs"
        body: dict[str, Any] = {
            "resources": {
                "repositories": {
                    "self": {"refName": f"refs/heads/{branch}"}
                }
            }
        }
        if variables:
            body["variables"] = {k: {"value": v} for k, v in variables.items()}

        response = self._client.post(url, json=body, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        data = response.json()
        logger.info("Triggered pipeline run: pipeline_id=%d run_id=%d", pipeline_id, data["id"])
        return AzurePipelineRun(
            id=data["id"],
            pipeline_id=pipeline_id,
            state=data.get("state", "notStarted"),
            result=data.get("result", "none"),
            url=data.get("_links", {}).get("self", {}).get("href", ""),
        )

    def poll_run_result(
        self,
        project: str,
        pipeline_id: int,
        run_id: int,
        timeout_seconds: int = 600,
        poll_interval_seconds: int = 15,
    ) -> AzurePipelineRun:
        """
        Poll a pipeline run until it completes or times out.
        Used by the build feedback loop.
        """
        url = f"{self._org_url}/{project}/_apis/pipelines/{pipeline_id}/runs/{run_id}"
        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:
            response = self._client.get(url, params={"api-version": self.API_VERSION})
            response.raise_for_status()
            data = response.json()
            state = data.get("state", "")
            result = data.get("result", "none")

            logger.debug("Run %d state=%s result=%s", run_id, state, result)

            if state == BuildState.COMPLETED:
                return AzurePipelineRun(
                    id=run_id,
                    pipeline_id=pipeline_id,
                    state=state,
                    result=result,
                    url=data.get("_links", {}).get("self", {}).get("href", ""),
                )
            time.sleep(poll_interval_seconds)

        raise TimeoutError(f"Run {run_id} did not complete within {timeout_seconds}s")

    def get_build_log(
        self,
        project: str,
        build_id: int,
        max_lines: int = 200,
    ) -> str:
        """
        Retrieve the build log for a completed run.
        Used by the AI agent to reason about build failures.
        Returns the last max_lines lines to stay within token budget.
        """
        # First get the list of log entries
        url = f"{self._org_url}/{project}/_apis/build/builds/{build_id}/logs"
        response = self._client.get(url, params={"api-version": self.API_VERSION})
        response.raise_for_status()
        logs = response.json().get("value", [])

        if not logs:
            return "(no logs available)"

        # Retrieve the last (most informative) log — typically the build task
        last_log_id = logs[-1]["id"]
        log_url = f"{self._org_url}/{project}/_apis/build/builds/{build_id}/logs/{last_log_id}"
        log_response = self._client.get(log_url, params={"api-version": self.API_VERSION})
        log_response.raise_for_status()

        lines = log_response.text.splitlines()
        if len(lines) > max_lines:
            lines = ["... (truncated, showing last lines) ..."] + lines[-max_lines:]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        try:
            r = self._client.get(
                f"{self._org_url}/_apis/projects",
                params={"api-version": self.API_VERSION},
                timeout=5,
            )
            return r.status_code == 200
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _to_pipeline(self, data: dict) -> AzurePipeline:
        return AzurePipeline(
            id=data["id"],
            name=data["name"],
            folder=data.get("folder", "\\"),
            revision=data.get("revision", 1),
            url=data.get("_links", {}).get("self", {}).get("href", ""),
        )

    def _to_repository(self, data: dict, project: str) -> AzureRepository:
        return AzureRepository(
            id=data["id"],
            name=data["name"],
            project=project,
            default_branch=data.get("defaultBranch", "refs/heads/main").replace("refs/heads/", ""),
            remote_url=data.get("remoteUrl", ""),
        )
