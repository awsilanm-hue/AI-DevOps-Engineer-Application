"""Unit tests for PipelineValidator. Deterministic — no LLM."""
import pytest
from engineering.pipeline.models import GeneratedPipeline, ValidationResult
from engineering.pipeline.validator import PipelineValidator
from engineering.policy.engine import PolicyEngine


def make_policy(**kwargs):
    engine = PolicyEngine()
    engine.load_from_dict(kwargs)
    return engine.get_model()


def make_pipeline(yaml_content: str, platform: str = "azure_devops") -> GeneratedPipeline:
    return GeneratedPipeline(
        yaml_content=yaml_content,
        template_used="company-cpp-cmake-linux",
        platform=platform,
        validation=ValidationResult(is_valid=True),
    )


@pytest.fixture
def validator():
    return PipelineValidator()


class TestYAMLSyntax:
    def test_valid_yaml_passes(self, validator):
        p = make_pipeline("extends:\n  template: company@templates\n  parameters:\n    key: value\n")
        assert validator.validate(p, make_policy()).is_valid

    def test_invalid_yaml_fails(self, validator):
        p = make_pipeline("extends: [\nbroken yaml")
        result = validator.validate(p, make_policy())
        assert not result.is_valid
        assert any("YAML" in e for e in result.errors)


class TestTemplateReference:
    def test_azure_requires_extends(self, validator):
        p = make_pipeline("stages:\n  - build\n", platform="azure_devops")
        result = validator.validate(p, make_policy())
        assert not result.is_valid
        assert any("extends" in e for e in result.errors)

    def test_azure_with_extends_passes(self, validator):
        p = make_pipeline("extends:\n  template: company@templates\n  parameters:\n    k: v\n")
        assert validator.validate(p, make_policy()).is_valid

    def test_gitlab_requires_include(self, validator):
        p = make_pipeline("stages:\n  - build\n", platform="gitlab")
        result = validator.validate(p, make_policy())
        assert not result.is_valid
        assert any("include" in e for e in result.errors)


class TestMandatoryStages:
    def test_missing_stage_fails(self, validator):
        p = make_pipeline("extends:\n  template: company@templates\n  parameters:\n    stages: build\n")
        policy = make_policy(mandatory_stages=["build", "test", "security_scan"])
        result = validator.validate(p, policy)
        assert not result.is_valid
        assert any("security_scan" in e for e in result.errors)

    def test_all_stages_present_passes(self, validator):
        p = make_pipeline("extends:\n  template: co@t\n  parameters:\n    s: build,test,security_scan\n")
        policy = make_policy(mandatory_stages=["build", "test", "security_scan"])
        assert validator.validate(p, policy).is_valid


class TestForbiddenPatterns:
    def test_forbidden_pattern_fails(self, validator):
        p = make_pipeline("extends:\n  template: co@t\n  parameters:\n    password: secret123\n")
        policy = make_policy(forbidden_patterns=["password:"])
        result = validator.validate(p, policy)
        assert not result.is_valid
        assert any("password:" in e for e in result.errors)
