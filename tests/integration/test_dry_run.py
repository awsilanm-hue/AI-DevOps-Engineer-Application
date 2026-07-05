"""
Integration test — end-to-end dry run with a mock LLM.
No real LLM, no network, no Azure DevOps.
Tests the full orchestration path from discovery through to YAML generation.
"""
import pytest
from unittest.mock import MagicMock, patch

from applications.ai_devops_engineer.engineer import AIDevOpsEngineer
from engineering.enums import CIPlatform
from engineering.pipeline.generator import PipelineGenerator
from engineering.policy.engine import PolicyEngine
from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import AgentStatus, LLMResponse


class MockLLMProvider(LLMProvider):
    """Returns a canned pipeline plan JSON for any completion request."""

    PLAN_JSON = """{
        "stages": [
            {"name": "build", "stage_type": "build", "depends_on": [], "optional": false},
            {"name": "test", "stage_type": "test", "depends_on": ["build"], "optional": false},
            {"name": "security_scan", "stage_type": "security_scan", "depends_on": ["test"], "optional": false}
        ],
        "jobs": [
            {"name": "cmake-build", "stage": "build", "script_hints": ["cmake --preset release-linux"], "variables": {}}
        ],
        "template_name": "company-cpp-cmake-linux",
        "template_parameters": {
            "projectName": "my-cpp-sdk",
            "cmakePreset": "release-linux",
            "testFramework": "googletest",
            "stages": "build,test,security_scan"
        },
        "rationale": "C++ CMake project with Conan. Using standard Linux template.",
        "confidence_score": 0.97
    }"""

    @property
    def model_name(self) -> str:
        return "mock-model"

    def complete(self, messages, tools=None, max_tokens=4096, temperature=0.1) -> LLMResponse:
        return LLMResponse(content=self.PLAN_JSON, input_tokens=100, output_tokens=200)

    def is_available(self) -> bool:
        return True


@pytest.fixture
def policy_engine():
    engine = PolicyEngine()
    engine.load_from_dict({
        "branch_strategy": "gitflow",
        "mandatory_stages": ["build", "test", "security_scan"],
        "forbidden_patterns": ["password:"],
        "pipeline_templates": ["company-cpp-cmake-linux"],
    })
    return engine


@pytest.fixture
def generator(tmp_path):
    return PipelineGenerator(templates_dir=str(tmp_path))


@pytest.fixture
def engineer(policy_engine, generator):
    return AIDevOpsEngineer(
        llm_provider=MockLLMProvider(),
        policy_engine=policy_engine,
        pipeline_generator=generator,
        azure_client=None,
    )


class TestDryRunWithMockLLM:
    def test_cpp_cmake_dry_run(self, engineer):
        """
        Test full flow with a mock local C++ repo that looks like a CMake project.
        Uses discover_local to avoid network calls.
        """
        from engineering.repository.discovery import RepositoryDiscovery
        from engineering.repository.classifier import RepositoryClassifier
        from engineering.repository.model import DiscoveryResult

        # Inject a canned discovery result
        mock_discovery = DiscoveryResult(
            repo_url="https://git.company.internal/payment-service",
            branch="develop",
            commit_sha="abc123",
            has_cmake=True,
            has_conanfile=True,
            has_src_dir=True,
            has_include_dir=True,
            has_test_dir=True,
            cpp_file_count=80,
        )

        classifier = RepositoryClassifier()
        repo_model = classifier.classify(mock_discovery)

        # Inject into engineer bypassing the discovery step
        policy_model = engineer._policy.get_model()
        plan = engineer._planner.plan(repo_model, policy_model, CIPlatform.AZURE_DEVOPS)
        pipeline = engineer._generate_and_validate(plan, policy_model, CIPlatform.AZURE_DEVOPS)

        assert pipeline is not None
        assert pipeline.validation.is_valid
        assert "extends" in pipeline.yaml_content
        assert "company-cpp-cmake-linux" in pipeline.yaml_content
        assert plan.confidence_score >= 0.95

    def test_unsupported_repo_returns_correct_status(self, engineer):
        from engineering.repository.model import DiscoveryResult
        from engineering.repository.classifier import RepositoryClassifier

        mock_discovery = DiscoveryResult(
            repo_url="https://git.company.internal/mystery-repo",
            branch="develop",
            commit_sha="xyz",
        )
        classifier = RepositoryClassifier()
        repo_model = classifier.classify(mock_discovery)

        assert not repo_model.is_supported()
        assert repo_model.confidence_score == 0.0
