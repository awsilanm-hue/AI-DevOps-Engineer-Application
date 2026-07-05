"""
Repository Classifier — Stage 3 of Repository Intelligence.

Deterministic. No AI. Fast.
Applies classification rules to a DiscoveryResult and produces
a RepositoryModel with a confidence score.
"""
from __future__ import annotations
import logging

from engineering.enums import (
    BuildSystem, CIPlatform, Compiler, Language,
    PackageManager, ProjectType, SupportStatus, TestFramework,
)
from engineering.repository.model import DiscoveryResult, RepositoryModel

logger = logging.getLogger(__name__)


class RepositoryClassifier:
    """Stage 3: Apply classification rules to DiscoveryResult."""

    def classify(self, discovery: DiscoveryResult) -> RepositoryModel:
        notes: list[str] = []
        language       = self._detect_language(discovery, notes)
        build_system   = self._detect_build_system(discovery, language, notes)
        project_type   = self._detect_project_type(discovery, language, build_system, notes)
        test_framework = self._detect_test_framework(discovery, language, notes)
        package_mgr    = self._detect_package_manager(discovery, language, notes)
        compiler       = self._detect_compiler(discovery, language, notes)
        existing_ci, ci_platform = self._detect_ci(discovery, notes)
        support_status, unsupported_reason = self._check_support(discovery, language, build_system, notes)
        confidence = self._compute_confidence(discovery, language, build_system, project_type, support_status, notes)

        model = RepositoryModel(
            repo_url=discovery.repo_url,
            branch=discovery.branch,
            commit_sha=discovery.commit_sha,
            project_type=project_type,
            primary_language=language,
            build_system=build_system,
            test_framework=test_framework,
            package_manager=package_mgr,
            is_monorepo=False,
            modules=[],
            has_dockerfile=discovery.has_dockerfile,
            has_existing_ci=existing_ci,
            existing_ci_platform=ci_platform,
            support_status=support_status,
            unsupported_reason=unsupported_reason,
            confidence_score=confidence,
            classification_notes=notes,
            cmake_version=discovery.cmake_version,
            has_cmake_presets=discovery.has_cmake_presets,
            compiler=compiler,
            has_vcpkg_manifest=discovery.has_vcpkg_json,
            build_hints=discovery.build_hints,
        )
        logger.info("Classified: %s", model.summary())
        return model

    def _detect_language(self, d: DiscoveryResult, notes: list[str]) -> Language:
        counts = {
            Language.CPP:    d.cpp_file_count,
            Language.JAVA:   d.java_file_count,
            Language.PYTHON: d.python_file_count,
            Language.NODEJS: d.js_ts_file_count,
        }
        dominant = max(counts, key=lambda l: counts[l])
        if counts[dominant] == 0:
            notes.append("No recognized source files found")
            return Language.UNKNOWN

        total = sum(counts.values())
        ratio = counts[dominant] / total if total > 0 else 0

        # Build-file overrides
        if d.has_cmake:
            notes.append("CMakeLists.txt present: overriding to C++")
            return Language.CPP
        if d.has_pom_xml and dominant != Language.JAVA:
            notes.append("pom.xml present: overriding to Java")
            return Language.JAVA

        notes.append(f"Primary language: {dominant.value} ({ratio:.0%} of source files)")
        return dominant

    def _detect_build_system(self, d: DiscoveryResult, lang: Language, notes: list[str]) -> BuildSystem:
        if d.has_cmake:         return BuildSystem.CMAKE
        if d.has_pom_xml:       return BuildSystem.MAVEN
        if d.has_gradle:        return BuildSystem.GRADLE
        if d.has_pyproject_toml: return BuildSystem.POETRY
        if d.has_setup_py:      return BuildSystem.PIP
        if d.has_package_json:  return BuildSystem.NPM
        notes.append("No recognized build system detected")
        return BuildSystem.UNKNOWN

    def _detect_project_type(self, d, lang, build, notes) -> ProjectType:
        if lang == Language.CPP:
            if d.has_include_dir and not d.has_src_dir:
                return ProjectType.CPP_LIBRARY
            if d.has_include_dir and d.has_src_dir:
                return ProjectType.CPP_SDK
            return ProjectType.CPP_APPLICATION
        if lang == Language.JAVA:   return ProjectType.JAVA_SPRING
        if lang == Language.PYTHON: return ProjectType.PYTHON_SERVICE
        if lang == Language.NODEJS: return ProjectType.NODEJS_SERVICE
        return ProjectType.UNKNOWN

    def _detect_test_framework(self, d, lang, notes) -> TestFramework | None:
        if lang == Language.CPP:
            return TestFramework.GOOGLETEST if d.has_test_dir else None
        if lang == Language.JAVA:   return TestFramework.JUNIT
        if lang == Language.PYTHON: return TestFramework.PYTEST
        if lang == Language.NODEJS: return TestFramework.JEST
        return None

    def _detect_package_manager(self, d, lang, notes) -> PackageManager | None:
        if lang == Language.CPP:
            if d.has_conanfile:  return PackageManager.CONAN
            if d.has_vcpkg_json: return PackageManager.VCPKG
            return None
        if lang == Language.JAVA:
            if d.has_pom_xml: return PackageManager.MAVEN
            if d.has_gradle:  return PackageManager.GRADLE
        if lang == Language.PYTHON:
            return PackageManager.POETRY if d.has_pyproject_toml else PackageManager.PIP
        if lang == Language.NODEJS:
            return PackageManager.NPM
        return None

    def _detect_compiler(self, d, lang, notes) -> Compiler | None:
        if lang != Language.CPP:
            return None
        notes.append("C++ compiler: GCC assumed (Linux default)")
        return Compiler.GCC

    def _detect_ci(self, d, notes) -> tuple[bool, CIPlatform | None]:
        if d.has_azure_pipeline:
            notes.append("Existing CI: Azure DevOps detected")
            return True, CIPlatform.AZURE_DEVOPS
        if d.has_gitlab_ci:
            notes.append("Existing CI: GitLab CI detected")
            return True, CIPlatform.GITLAB
        return False, None

    def _check_support(self, d, lang, build, notes) -> tuple[SupportStatus, str | None]:
        if lang == Language.UNKNOWN:
            reason = "Could not detect primary programming language"
            notes.append(f"UNSUPPORTED: {reason}")
            return SupportStatus.UNSUPPORTED, reason
        supported = {Language.CPP, Language.JAVA, Language.PYTHON, Language.NODEJS, Language.REACT}
        if lang not in supported:
            reason = f"Language '{lang.value}' not in v1 supported set"
            notes.append(f"UNSUPPORTED: {reason}")
            return SupportStatus.UNSUPPORTED, reason
        if lang == Language.CPP and build not in (BuildSystem.CMAKE, BuildSystem.UNKNOWN):
            reason = f"C++ build system '{build.value}' not supported (only CMake)"
            notes.append(f"UNSUPPORTED: {reason}")
            return SupportStatus.UNSUPPORTED, reason
        return SupportStatus.SUPPORTED, None

    def _compute_confidence(self, d, lang, build, project_type, support, notes) -> float:
        if support == SupportStatus.UNSUPPORTED:
            return 0.0
        if lang == Language.UNKNOWN:
            return 0.0
        score = 1.0
        if build == BuildSystem.UNKNOWN:
            score -= 0.25
            notes.append("Confidence penalty: build system unknown (-0.25)")
        if project_type in (ProjectType.UNKNOWN, ProjectType.UNSUPPORTED):
            score -= 0.20
            notes.append("Confidence penalty: project type unknown (-0.20)")
        total = d.cpp_file_count + d.java_file_count + d.python_file_count + d.js_ts_file_count
        if total > 0:
            dominant_count = max(d.cpp_file_count, d.java_file_count, d.python_file_count, d.js_ts_file_count)
            ratio = dominant_count / total
            if ratio < 0.7:
                score -= 0.15
                notes.append(f"Confidence penalty: mixed languages ({ratio:.0%}) (-0.15)")
        return round(max(0.0, min(1.0, score)), 2)
