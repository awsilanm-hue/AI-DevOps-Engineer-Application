"""
Policy Engine — central authority for organizational engineering standards.

The LLM never invents policies. It only applies the PolicyModel it receives.

Policy sources: YAML files (primary, Git-versioned), JSON, Markdown, Confluence (future).
All sources normalize into a single PolicyModel.
"""
from __future__ import annotations
import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)


@dataclass
class ArtifactRepository:
    url: str
    release_repo: str
    snapshot_repo: str
    type: str = "jfrog"


@dataclass
class SecurityTool:
    name: str
    enabled: bool = True
    fail_on_findings: bool = True
    severity_threshold: str = "HIGH"


@dataclass
class QualityTool:
    name: str
    enabled: bool = True
    fail_threshold: str | None = None


@dataclass
class NamingConventions:
    pipeline_prefix: str = ""
    artifact_prefix: str = ""
    branch_pattern: str = ".*"


@dataclass
class PolicyModel:
    """
    Normalized representation of all organizational engineering standards.
    Provided to the LLM during pipeline planning reasoning.
    """
    branch_strategy: str = "gitflow"
    default_branch: str = "develop"
    versioning_policy: str = "semver"
    deployment_strategy: str = "rolling"

    artifact_repository: ArtifactRepository | None = None
    container_registry: str | None = None

    security_scanners: list[SecurityTool] = field(default_factory=list)
    code_quality_tools: list[QualityTool] = field(default_factory=list)

    pipeline_templates: list[str] = field(default_factory=list)
    mandatory_stages: list[str] = field(default_factory=list)
    forbidden_patterns: list[str] = field(default_factory=list)

    naming_conventions: NamingConventions = field(default_factory=NamingConventions)

    # Azure DevOps specific
    azure_devops_collection: str = "DevOps"
    azure_devops_project: str = "AI_DevOps"
    azure_devops_templates_repo: str = "pipeline-templates"

    def to_llm_context(self) -> str:
        lines = [
            "=== ORGANIZATIONAL POLICY STANDARDS ===",
            f"Branch strategy: {self.branch_strategy}",
            f"Default branch: {self.default_branch}",
            f"Versioning: {self.versioning_policy}",
            f"Deployment strategy: {self.deployment_strategy}",
            f"Azure DevOps collection: {self.azure_devops_collection}",
            f"Azure DevOps DevOps project: {self.azure_devops_project}",
        ]
        if self.artifact_repository:
            ar = self.artifact_repository
            lines.append(f"Artifact repository: {ar.url} (release={ar.release_repo}, snapshot={ar.snapshot_repo})")
        if self.mandatory_stages:
            lines.append(f"Mandatory pipeline stages: {', '.join(self.mandatory_stages)}")
        if self.forbidden_patterns:
            lines.append(f"Forbidden patterns: {', '.join(self.forbidden_patterns)}")
        if self.security_scanners:
            scanners = [f"{s.name}(enabled={s.enabled})" for s in self.security_scanners]
            lines.append(f"Security scanners: {', '.join(scanners)}")
        if self.code_quality_tools:
            tools = [t.name for t in self.code_quality_tools if t.enabled]
            lines.append(f"Quality tools: {', '.join(tools)}")
        if self.pipeline_templates:
            lines.append(f"Available templates: {', '.join(self.pipeline_templates)}")
        return "\n".join(lines)


class PolicyEngine:
    """
    Loads policy from one or more sources and normalizes into PolicyModel.
    PolicyModel is cached and invalidated on reload().
    """

    def __init__(self) -> None:
        self._model: PolicyModel | None = None
        self._sources: list[str] = []

    def load_from_directory(self, policy_dir: str | Path) -> None:
        policy_dir = Path(policy_dir)
        if not policy_dir.is_dir():
            raise FileNotFoundError(f"Policy directory not found: {policy_dir}")
        merged: dict = {}
        yaml_files = sorted(policy_dir.glob("*.yml")) + sorted(policy_dir.glob("*.yaml"))
        for f in yaml_files:
            logger.info("Loading policy file: %s", f)
            with f.open() as fh:
                data = yaml.safe_load(fh) or {}
            merged = self._deep_merge(merged, data)
            self._sources.append(str(f))
        self._model = self._normalize(merged)
        logger.info("Policy loaded from %d files", len(yaml_files))

    def load_from_dict(self, data: dict) -> None:
        self._model = self._normalize(data)

    def get_model(self) -> PolicyModel:
        if self._model is None:
            logger.warning("No policy loaded — returning defaults")
            self._model = PolicyModel()
        return self._model

    def reload(self) -> None:
        if self._sources:
            first_dir = str(Path(self._sources[0]).parent)
            self._sources.clear()
            self._model = None
            self.load_from_directory(first_dir)

    def _normalize(self, data: dict) -> PolicyModel:
        model = PolicyModel()
        model.branch_strategy    = data.get("branch_strategy", model.branch_strategy)
        model.default_branch     = data.get("default_branch", model.default_branch)
        model.versioning_policy  = data.get("versioning_policy", model.versioning_policy)
        model.deployment_strategy = data.get("deployment_strategy", model.deployment_strategy)
        model.mandatory_stages   = data.get("mandatory_stages", model.mandatory_stages)
        model.forbidden_patterns = data.get("forbidden_patterns", model.forbidden_patterns)
        model.pipeline_templates = data.get("pipeline_templates", model.pipeline_templates)

        ar = data.get("artifact_repository")
        if ar:
            model.artifact_repository = ArtifactRepository(
                url=ar.get("url", ""),
                release_repo=ar.get("release_repo", "libs-release-local"),
                snapshot_repo=ar.get("snapshot_repo", "libs-snapshot-local"),
                type=ar.get("type", "jfrog"),
            )
        for s in data.get("security_scanners", []):
            model.security_scanners.append(SecurityTool(
                name=s["name"],
                enabled=s.get("enabled", True),
                fail_on_findings=s.get("fail_on_findings", True),
                severity_threshold=s.get("severity_threshold", "HIGH"),
            ))
        for t in data.get("code_quality_tools", []):
            model.code_quality_tools.append(QualityTool(
                name=t["name"], enabled=t.get("enabled", True),
                fail_threshold=t.get("fail_threshold"),
            ))
        nc = data.get("naming_conventions", {})
        model.naming_conventions = NamingConventions(
            pipeline_prefix=nc.get("pipeline_prefix", ""),
            artifact_prefix=nc.get("artifact_prefix", ""),
            branch_pattern=nc.get("branch_pattern", ".*"),
        )
        ado = data.get("azure_devops", {})
        model.azure_devops_collection     = ado.get("collection", model.azure_devops_collection)
        model.azure_devops_project        = ado.get("project", model.azure_devops_project)
        model.azure_devops_templates_repo = ado.get("templates_repo", model.azure_devops_templates_repo)
        return model

    def _deep_merge(self, base: dict, override: dict) -> dict:
        result = dict(base)
        for k, v in override.items():
            if k in result and isinstance(result[k], dict) and isinstance(v, dict):
                result[k] = self._deep_merge(result[k], v)
            elif k in result and isinstance(result[k], list) and isinstance(v, list):
                result[k] = result[k] + v
            else:
                result[k] = v
        return result
