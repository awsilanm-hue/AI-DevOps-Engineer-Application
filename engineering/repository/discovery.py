"""
Repository Discovery — Stage 1 of Repository Intelligence.

Fully deterministic. No AI. No interpretation.
Clones the repository, reads the directory tree,
detects files by name/extension, collects metadata.
"""
from __future__ import annotations
import logging
import os
import re
import subprocess
import tempfile
from pathlib import Path

import yaml

from engineering.repository.model import DiscoveryResult

logger = logging.getLogger(__name__)

_BUILD_INDICATORS = {
    "CMakeLists.txt":      "has_cmake",
    "CMakePresets.json":   "has_cmake_presets",
    "conanfile.txt":       "has_conanfile",
    "conanfile.py":        "has_conanfile",
    "vcpkg.json":          "has_vcpkg_json",
    "pom.xml":             "has_pom_xml",
    "build.gradle":        "has_gradle",
    "build.gradle.kts":    "has_gradle",
    "package.json":        "has_package_json",
    "pyproject.toml":      "has_pyproject_toml",
    "setup.py":            "has_setup_py",
    "Dockerfile":          "has_dockerfile",
    "azure-pipelines.yml": "has_azure_pipeline",
    ".gitlab-ci.yml":      "has_gitlab_ci",
}

_CPP_EXT    = {".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".hxx"}
_JAVA_EXT   = {".java"}
_PYTHON_EXT = {".py"}
_JS_EXT     = {".js", ".ts", ".jsx", ".tsx"}
_SKIP_DIRS  = {"node_modules", "__pycache__", "build", "dist", ".git", ".github"}


class RepositoryDiscovery:
    """Stage 1: Pure I/O. Facts only."""

    def __init__(self, clone_depth: int = 1, tree_depth: int = 3) -> None:
        self._clone_depth = clone_depth
        self._tree_depth = tree_depth

    def discover(self, repo_url: str, branch: str = "develop") -> DiscoveryResult:
        logger.info("Discovering repository: %s@%s", repo_url, branch)
        with tempfile.TemporaryDirectory(prefix="eaip_discovery_") as tmpdir:
            clone_dir = os.path.join(tmpdir, "repo")
            self._clone(repo_url, branch, clone_dir)
            commit_sha = self._get_commit_sha(clone_dir)
            return self._scan(repo_url, branch, commit_sha, Path(clone_dir))

    def discover_local(self, local_path: str, repo_url: str = "local", branch: str = "develop") -> DiscoveryResult:
        logger.info("Discovering local repository: %s", local_path)
        path = Path(local_path)
        commit_sha = self._get_commit_sha(local_path) or "unknown"
        return self._scan(repo_url, branch, commit_sha, path)

    def _clone(self, repo_url: str, branch: str, dest: str) -> None:
        cmd = ["git", "clone", "--depth", str(self._clone_depth),
               "--branch", branch, "--single-branch", repo_url, dest]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(f"Git clone failed: {result.stderr.strip()}")

    def _get_commit_sha(self, repo_dir: str) -> str:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_dir, capture_output=True, text=True,
        )
        return result.stdout.strip() if result.returncode == 0 else "unknown"

    def _scan(self, repo_url: str, branch: str, commit_sha: str, root: Path) -> DiscoveryResult:
        result = DiscoveryResult(repo_url=repo_url, branch=branch, commit_sha=commit_sha)

        result.has_src_dir     = (root / "src").is_dir()
        result.has_include_dir = (root / "include").is_dir()
        result.has_test_dir    = any((root / d).is_dir() for d in ("test", "tests", "Test", "Tests"))
        result.has_lib_dir     = any((root / d).is_dir() for d in ("lib", "libs"))

        # Check build indicators in top-level and immediate subdirs
        search_roots = [root] + [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
        for sr in search_roots:
            for filename, attr in _BUILD_INDICATORS.items():
                if (sr / filename).exists():
                    setattr(result, attr, True)

        # Check for EAIP integration hints
        eaip_hints_path = root / ".eaip" / "build-hints.yml"
        if eaip_hints_path.exists():
            result.has_eaip_hints = True
            try:
                with eaip_hints_path.open() as f:
                    result.build_hints = yaml.safe_load(f) or {}
            except Exception:
                pass

        # Count source files by language
        detected_languages = set()
        for file_path in root.rglob("*"):
            if not file_path.is_file():
                continue
            parts = file_path.relative_to(root).parts
            if any(p.startswith(".") or p in _SKIP_DIRS for p in parts):
                continue
            ext = file_path.suffix.lower()
            if ext in _CPP_EXT:
                result.cpp_file_count += 1
                detected_languages.add("cpp")
            elif ext in _JAVA_EXT:
                result.java_file_count += 1
                detected_languages.add("java")
            elif ext in _PYTHON_EXT:
                result.python_file_count += 1
                detected_languages.add("python")
            elif ext in _JS_EXT:
                result.js_ts_file_count += 1
                detected_languages.add("javascript")

        result.detected_languages = sorted(detected_languages)

        cmake_file = root / "CMakeLists.txt"
        if cmake_file.exists():
            try:
                content = cmake_file.read_text(errors="ignore")
                m = re.search(r"cmake_minimum_required\s*\(\s*VERSION\s+([\d.]+)", content, re.IGNORECASE)
                if m:
                    result.cmake_version = m.group(1)
            except Exception:
                pass

        result.directory_tree = self._build_tree(root, self._tree_depth)

        logger.info(
            "Discovery complete: cpp=%d java=%d py=%d js=%d languages=%s hints=%s",
            result.cpp_file_count, result.java_file_count,
            result.python_file_count, result.js_ts_file_count,
            result.detected_languages, result.has_eaip_hints,
        )
        return result

    def _build_tree(self, root: Path, max_depth: int) -> list[str]:
        tree: list[str] = []
        self._walk(root, root, 0, max_depth, tree)
        return tree[:500]

    def _walk(self, root: Path, current: Path, depth: int, max_depth: int, out: list[str]) -> None:
        if depth > max_depth:
            return
        indent = "  " * depth
        try:
            entries = sorted(current.iterdir(), key=lambda p: (p.is_file(), p.name))
        except PermissionError:
            return
        for entry in entries:
            if entry.name.startswith(".") or entry.name in _SKIP_DIRS:
                continue
            out.append(f"{indent}{entry.name}{'/' if entry.is_dir() else ''}")
            if entry.is_dir():
                self._walk(root, entry, depth + 1, max_depth, out)
