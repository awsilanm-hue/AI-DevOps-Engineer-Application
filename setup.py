from setuptools import setup, find_packages

setup(
    name="enterprise-ai-engineering-platform",
    version="1.0.0",
    description="AI DevOps Engineer — Enterprise AI Engineering Platform",
    packages=find_packages(exclude=["tests*"]),
    python_requires=">=3.12",
    install_requires=[
        "httpx>=0.27.0",
        "pyyaml>=6.0.2",
        "pydantic>=2.7.0",
    ],
    extras_require={
        "dev": [
            "pytest>=8.0",
            "pytest-asyncio>=0.23",
            "pytest-cov>=5.0",
        ],
    },
    entry_points={
        "console_scripts": [
            "eaip=applications.ai_devops_engineer.cli:main",
        ],
    },
)
