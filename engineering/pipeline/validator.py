"""
Pipeline Validator — deterministic multi-check validation.
Runs after every generation attempt. Up to 3 correction attempts before FAILED.
"""
from __future__ import annotations
import logging
import re

import yaml

from engineering.pipeline.models import GeneratedPipeline, ValidationResult
from engineering.policy.engine import PolicyModel

logger = logging.getLogger(__name__)


class PipelineValidator:

    def validate(self, pipeline: GeneratedPipeline, policy: PolicyModel) -> ValidationResult:
        result = ValidationResult(is_valid=True)

        self._check_yaml_syntax(pipeline.yaml_content, result)
        if not result.is_valid:
            pipeline.validation = result
            return result

        parsed = yaml.safe_load(pipeline.yaml_content)
        self._check_template_reference(parsed, pipeline.platform, result)
        self._check_mandatory_stages(parsed, policy, result)
        self._check_forbidden_patterns(pipeline.yaml_content, policy, result)
        self._check_artifact_config(parsed, policy, result)

        pipeline.validation = result
        if result.is_valid:
            logger.info("Pipeline validation passed (warnings=%d)", len(result.warnings))
        else:
            logger.warning("Pipeline validation failed: %s", "; ".join(result.errors))
        return result

    def _check_yaml_syntax(self, content: str, result: ValidationResult) -> None:
        try:
            yaml.safe_load(content)
        except yaml.YAMLError as exc:
            result.add_error(f"YAML syntax error: {exc}")

    def _check_template_reference(self, parsed: dict, platform: str, result: ValidationResult) -> None:
        if platform == "azure_devops":
            if "extends" not in parsed:
                result.add_error("Azure DevOps pipeline must use 'extends' to reference a company template")
            else:
                extends = parsed["extends"]
                if not isinstance(extends, dict) or "template" not in extends:
                    result.add_error("'extends' must have a 'template' key")
        elif platform == "gitlab":
            if "include" not in parsed:
                result.add_error("GitLab pipeline must use 'include' to reference a company template")

    def _check_mandatory_stages(self, parsed: dict, policy: PolicyModel, result: ValidationResult) -> None:
        if not policy.mandatory_stages:
            return
        yaml_str = yaml.dump(parsed)
        for stage in policy.mandatory_stages:
            if stage not in yaml_str:
                result.add_error(f"Mandatory stage '{stage}' not referenced in the generated pipeline")

    def _check_forbidden_patterns(self, content: str, policy: PolicyModel, result: ValidationResult) -> None:
        for pattern in policy.forbidden_patterns:
            if re.search(pattern, content):
                result.add_error(f"Forbidden pattern found in pipeline: '{pattern}'")

    def _check_artifact_config(self, parsed: dict, policy: PolicyModel, result: ValidationResult) -> None:
        if policy.artifact_repository is None:
            return
        yaml_str = yaml.dump(parsed)
        ar = policy.artifact_repository
        if ar.url and ar.url not in yaml_str and ar.release_repo not in yaml_str:
            result.add_warning(
                f"Artifact repository '{ar.url}' not referenced. Verify template handles publishing."
            )
