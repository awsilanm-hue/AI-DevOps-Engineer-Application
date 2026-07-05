"""Unit tests for RepositoryClassifier. No LLM, no network, no filesystem."""
import pytest

from engineering.enums import BuildSystem, CIPlatform, Language, PackageManager, ProjectType, SupportStatus, TestFramework
from engineering.repository.classifier import RepositoryClassifier
from engineering.repository.model import DiscoveryResult


def make_discovery(**kwargs) -> DiscoveryResult:
    defaults = dict(repo_url="https://git.company.internal/my-repo", branch="develop", commit_sha="abc123")
    defaults.update(kwargs)
    return DiscoveryResult(**defaults)


@pytest.fixture
def classifier():
    return RepositoryClassifier()


class TestCppClassification:
    def test_cmake_with_conan(self, classifier):
        d = make_discovery(has_cmake=True, has_conanfile=True, has_src_dir=True, has_include_dir=True, has_test_dir=True, cpp_file_count=80)
        m = classifier.classify(d)
        assert m.primary_language == Language.CPP
        assert m.build_system == BuildSystem.CMAKE
        assert m.package_manager == PackageManager.CONAN
        assert m.project_type == ProjectType.CPP_SDK
        assert m.test_framework == TestFramework.GOOGLETEST
        assert m.support_status == SupportStatus.SUPPORTED
        assert m.confidence_score >= 0.95

    def test_cmake_with_vcpkg(self, classifier):
        d = make_discovery(has_cmake=True, has_vcpkg_json=True, has_cmake_presets=True, has_src_dir=True, cpp_file_count=50)
        m = classifier.classify(d)
        assert m.primary_language == Language.CPP
        assert m.package_manager == PackageManager.VCPKG
        assert m.has_cmake_presets is True

    def test_mixed_languages_lower_confidence(self, classifier):
        d = make_discovery(has_cmake=True, cpp_file_count=30, java_file_count=25, python_file_count=20)
        m = classifier.classify(d)
        assert m.confidence_score < 0.95


class TestJavaClassification:
    def test_maven_project(self, classifier):
        d = make_discovery(has_pom_xml=True, java_file_count=120)
        m = classifier.classify(d)
        assert m.primary_language == Language.JAVA
        assert m.build_system == BuildSystem.MAVEN
        assert m.package_manager == PackageManager.MAVEN
        assert m.support_status == SupportStatus.SUPPORTED

    def test_gradle_project(self, classifier):
        d = make_discovery(has_gradle=True, java_file_count=80)
        m = classifier.classify(d)
        assert m.primary_language == Language.JAVA
        assert m.build_system == BuildSystem.GRADLE


class TestPythonClassification:
    def test_poetry_project(self, classifier):
        d = make_discovery(has_pyproject_toml=True, python_file_count=60)
        m = classifier.classify(d)
        assert m.primary_language == Language.PYTHON
        assert m.build_system == BuildSystem.POETRY


class TestSupportStatus:
    def test_unknown_language_is_unsupported(self, classifier):
        d = make_discovery()
        m = classifier.classify(d)
        assert m.support_status == SupportStatus.UNSUPPORTED
        assert m.confidence_score == 0.0

    def test_eaip_hints_preserved(self, classifier):
        d = make_discovery(has_cmake=True, cpp_file_count=50, build_hints={"cmake_preset": "release-linux"})
        m = classifier.classify(d)
        assert m.build_hints == {"cmake_preset": "release-linux"}


class TestCIDetection:
    def test_detects_azure_pipeline(self, classifier):
        d = make_discovery(has_cmake=True, cpp_file_count=40, has_azure_pipeline=True)
        m = classifier.classify(d)
        assert m.has_existing_ci is True
        assert m.existing_ci_platform == CIPlatform.AZURE_DEVOPS

    def test_detects_gitlab_ci(self, classifier):
        d = make_discovery(has_pom_xml=True, java_file_count=60, has_gitlab_ci=True)
        m = classifier.classify(d)
        assert m.has_existing_ci is True
        assert m.existing_ci_platform == CIPlatform.GITLAB


class TestConfidenceThresholds:
    def test_high_confidence_no_review(self, classifier):
        d = make_discovery(has_cmake=True, has_conanfile=True, cpp_file_count=100, has_src_dir=True, has_include_dir=True, has_test_dir=True)
        m = classifier.classify(d)
        assert not m.requires_human_review()
        assert not m.should_refuse()

    def test_summary_contains_key_fields(self, classifier):
        d = make_discovery(has_cmake=True, cpp_file_count=50)
        m = classifier.classify(d)
        assert "cpp" in m.summary()
        assert "cmake" in m.summary()
        assert "%" in m.summary()
