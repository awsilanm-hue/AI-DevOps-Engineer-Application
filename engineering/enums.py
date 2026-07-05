"""
Engineering domain enumerations.
Shared across repository, policy, pipeline, and evaluation modules.
"""
from enum import Enum


class Language(str, Enum):
    CPP = "cpp"
    JAVA = "java"
    PYTHON = "python"
    NODEJS = "nodejs"
    REACT = "react"
    UNKNOWN = "unknown"


class BuildSystem(str, Enum):
    CMAKE = "cmake"
    MAVEN = "maven"
    GRADLE = "gradle"
    NPM = "npm"
    YARN = "yarn"
    POETRY = "poetry"
    PIP = "pip"
    UNKNOWN = "unknown"


class TestFramework(str, Enum):
    GOOGLETEST = "googletest"
    CATCH2 = "catch2"
    JUNIT = "junit"
    PYTEST = "pytest"
    JEST = "jest"
    UNKNOWN = "unknown"


class PackageManager(str, Enum):
    CONAN = "conan"
    VCPKG = "vcpkg"
    MAVEN = "maven"
    GRADLE = "gradle"
    PIP = "pip"
    POETRY = "poetry"
    NPM = "npm"
    YARN = "yarn"
    UNKNOWN = "unknown"


class Compiler(str, Enum):
    GCC = "gcc"
    CLANG = "clang"
    MSVC = "msvc"
    UNKNOWN = "unknown"


class ProjectType(str, Enum):
    CPP_SDK = "cpp_sdk"
    CPP_APPLICATION = "cpp_application"
    CPP_LIBRARY = "cpp_library"
    JAVA_SPRING = "java_spring"
    JAVA_LIBRARY = "java_library"
    PYTHON_SERVICE = "python_service"
    PYTHON_LIBRARY = "python_library"
    NODEJS_SERVICE = "nodejs_service"
    REACT_APP = "react_app"
    MONOREPO = "monorepo"
    UNKNOWN = "unknown"
    UNSUPPORTED = "unsupported"


class CIPlatform(str, Enum):
    AZURE_DEVOPS = "azure_devops"
    GITLAB = "gitlab"


class SupportStatus(str, Enum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    PARTIAL = "partial"
