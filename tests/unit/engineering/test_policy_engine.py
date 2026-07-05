"""Unit tests for PolicyEngine."""
import pytest
from engineering.policy.engine import PolicyEngine, PolicyModel


class TestPolicyEngineFromDict:
    def test_empty_dict_returns_defaults(self):
        engine = PolicyEngine()
        engine.load_from_dict({})
        model = engine.get_model()
        assert isinstance(model, PolicyModel)
        assert model.branch_strategy == "gitflow"

    def test_full_policy_loaded(self):
        engine = PolicyEngine()
        engine.load_from_dict({
            "branch_strategy": "trunk",
            "mandatory_stages": ["build", "test", "security_scan"],
            "forbidden_patterns": ["password:", "secret:"],
            "pipeline_templates": ["company-cpp-cmake-linux"],
            "artifact_repository": {
                "url": "https://artifactory.company.internal",
                "release_repo": "libs-release-local",
                "snapshot_repo": "libs-snapshot-local",
            },
            "security_scanners": [
                {"name": "veracode", "enabled": True, "fail_on_findings": True, "severity_threshold": "HIGH"},
            ],
        })
        model = engine.get_model()
        assert model.branch_strategy == "trunk"
        assert "build" in model.mandatory_stages
        assert "security_scan" in model.mandatory_stages
        assert len(model.security_scanners) == 1
        assert model.security_scanners[0].name == "veracode"
        assert model.artifact_repository is not None

    def test_no_load_returns_defaults(self):
        engine = PolicyEngine()
        model = engine.get_model()
        assert isinstance(model, PolicyModel)

    def test_azure_devops_config(self):
        engine = PolicyEngine()
        engine.load_from_dict({
            "azure_devops": {
                "collection": "DevOps",
                "project": "AI_DevOps",
                "templates_repo": "pipeline-templates",
            }
        })
        model = engine.get_model()
        assert model.azure_devops_collection == "DevOps"
        assert model.azure_devops_project == "AI_DevOps"


class TestPolicyEngineFromDirectory:
    def test_load_from_yaml_directory(self, tmp_path):
        (tmp_path / "standards.yml").write_text("""
branch_strategy: gitflow
mandatory_stages:
  - build
  - test
security_scanners:
  - name: trivy
    enabled: true
    fail_on_findings: false
    severity_threshold: CRITICAL
""")
        engine = PolicyEngine()
        engine.load_from_directory(tmp_path)
        model = engine.get_model()
        assert model.branch_strategy == "gitflow"
        assert "build" in model.mandatory_stages
        assert len(model.security_scanners) == 1

    def test_nonexistent_directory_raises(self):
        engine = PolicyEngine()
        with pytest.raises(FileNotFoundError):
            engine.load_from_directory("/nonexistent/path")

    def test_multiple_files_merge_lists(self, tmp_path):
        (tmp_path / "01-base.yml").write_text("mandatory_stages:\n  - build\n  - test\n")
        (tmp_path / "02-security.yml").write_text("mandatory_stages:\n  - security_scan\n")
        engine = PolicyEngine()
        engine.load_from_directory(tmp_path)
        model = engine.get_model()
        assert "build" in model.mandatory_stages
        assert "test" in model.mandatory_stages
        assert "security_scan" in model.mandatory_stages


class TestPolicyModelLLMContext:
    def test_context_contains_key_fields(self):
        engine = PolicyEngine()
        engine.load_from_dict({
            "branch_strategy": "gitflow",
            "mandatory_stages": ["build", "test"],
            "artifact_repository": {
                "url": "https://artifactory.internal",
                "release_repo": "release",
                "snapshot_repo": "snapshot",
            },
            "azure_devops": {"collection": "DevOps", "project": "AI_DevOps"},
        })
        ctx = engine.get_model().to_llm_context()
        assert "gitflow" in ctx
        assert "build" in ctx
        assert "artifactory.internal" in ctx
        assert "AI_DevOps" in ctx
        assert "ORGANIZATIONAL POLICY STANDARDS" in ctx
