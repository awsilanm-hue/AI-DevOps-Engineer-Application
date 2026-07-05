"""
Repository Model — canonical structured representation of a repository.

Every downstream component consumes this model. Never raw repository files.
The LLM reasons from the RepositoryModel, not from thousands of source files.
"""
from __future__ import annotations
from dataclasses import dataclass, field

from engineering.enums import (
    BuildSystem, CIPlatform, Compiler, Language,
    PackageManager, ProjectType, SupportStatus, TestFramework,
)


@dataclass
class ModuleInfo:
    name: str
    path: str
    language: Language
    build_system: BuildSystem
    has_tests: bool = False


@dataclass
class DiscoveryResult:
    """Raw facts from Repository Discovery (Stage 1). Fully deterministic. No interpretation."""
    repo_url: str
    branch: str
    commit_sha: str

    has_cmake: bool = False
    has_cmake_presets: bool = False
    has_conanfile: bool = False
    has_vcpkg_json: bool = False
    has_pom_xml: bool = False
    has_gradle: bool = False
    has_package_json: bool = False
    has_pyproject_toml: bool = False
    has_setup_py: bool = False
    has_dockerfile: bool = False
    has_azure_pipeline: bool = False
    has_gitlab_ci: bool = False
    has_github_actions: bool = False
    has_eaip_hints: bool = False          # .eaip/build-hints.yml present

    cpp_file_count: int = 0
    java_file_count: int = 0
    python_file_count: int = 0
    js_ts_file_count: int = 0

    has_src_dir: bool = False
    has_test_dir: bool = False
    has_include_dir: bool = False
    has_lib_dir: bool = False

    cmake_version: str | None = None
    detected_languages: list[str] = field(default_factory=list)
    directory_tree: list[str] = field(default_factory=list)

    # Contents of .eaip/build-hints.yml if present
    build_hints: dict = field(default_factory=dict)


@dataclass
class RepositoryModel:
    """
    Canonical, structured representation of a repository.
    Produced by RepositoryClassifier (Stage 3).
    This is what the LLM reasons from.
    """
    repo_url: str
    branch: str
    commit_sha: str

    project_type: ProjectType
    primary_language: Language
    build_system: BuildSystem
    test_framework: TestFramework | None
    package_manager: PackageManager | None

    is_monorepo: bool
    modules: list[ModuleInfo]
    has_dockerfile: bool
    has_existing_ci: bool
    existing_ci_platform: CIPlatform | None

    support_status: SupportStatus
    unsupported_reason: str | None

    confidence_score: float
    classification_notes: list[str]

    # C++ specific
    cmake_version: str | None = None
    has_cmake_presets: bool = False
    compiler: Compiler | None = None
    conan_version: str | None = None
    has_vcpkg_manifest: bool = False

    # EAIP integration hints from dev team
    build_hints: dict = field(default_factory=dict)

    def is_supported(self) -> bool:
        return self.support_status == SupportStatus.SUPPORTED

    def requires_human_review(self) -> bool:
        return 0.70 <= self.confidence_score < 0.95

    def should_refuse(self) -> bool:
        return self.confidence_score < 0.70

    def summary(self) -> str:
        return (
            f"{self.project_type.value} | {self.primary_language.value} | "
            f"{self.build_system.value} | confidence={self.confidence_score:.0%}"
        )
