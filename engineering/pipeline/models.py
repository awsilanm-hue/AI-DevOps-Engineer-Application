"""Pipeline domain models."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum


class PipelineStageType(str, Enum):
    BUILD         = "build"
    TEST          = "test"
    SECURITY_SCAN = "security_scan"
    QUALITY       = "quality"
    PACKAGE       = "package"
    PUBLISH       = "publish"
    DEPLOY        = "deploy"
    DOCUMENTATION = "documentation"


@dataclass
class StageDefinition:
    name: str
    stage_type: PipelineStageType
    depends_on: list[str] = field(default_factory=list)
    optional: bool = False


@dataclass
class JobDefinition:
    name: str
    stage: str
    script_hints: list[str] = field(default_factory=list)
    variables: dict[str, str] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)


@dataclass
class PipelinePlan:
    """
    The AI reasoning output BEFORE generation.
    Reviewed by a human when confidence is in the 0.70–0.94 range.
    """
    stages: list[StageDefinition]
    jobs: list[JobDefinition]
    template_name: str
    template_parameters: dict[str, str]
    rationale: str
    confidence_score: float

    def requires_human_review(self) -> bool:
        return 0.70 <= self.confidence_score < 0.95

    def should_refuse(self) -> bool:
        return self.confidence_score < 0.70

    def stage_names(self) -> list[str]:
        return [s.name for s in self.stages]


@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)
        self.is_valid = False

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)


@dataclass
class GeneratedPipeline:
    """Final output: YAML content ready to push to the CI platform."""
    yaml_content: str
    template_used: str
    platform: str
    validation: ValidationResult
    generation_notes: list[str] = field(default_factory=list)
