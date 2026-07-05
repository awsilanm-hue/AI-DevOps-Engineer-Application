"""
Bootstrap — reads configuration and wires all dependencies.

Both the CLI and the future REST API call build_engineer().
Neither the CLI nor the API contains any wiring logic.
"""
from __future__ import annotations
import os
from pathlib import Path

import yaml

from applications.ai_devops_engineer.engineer import AIDevOpsEngineer
from engineering.pipeline.generator import PipelineGenerator
from engineering.policy.engine import PolicyEngine
from eaip_platform.llm.provider import LLMProvider
from eaip_platform.monitoring.metrics import configure_logging


def build_engineer(config_path: str | None = None) -> AIDevOpsEngineer:
    """
    Build a fully wired AIDevOpsEngineer from configuration.

    Config is loaded from (in priority order):
      1. Path passed as argument
      2. EAIP_CONFIG environment variable
      3. ./config/eaip.yml (default)
    """
    cfg_path = config_path or os.environ.get("EAIP_CONFIG", "config/eaip.yml")
    config = _load_config(cfg_path)

    log_level = config.get("logging", {}).get("level", "INFO")
    configure_logging(level=log_level)

    llm = _build_llm(config)
    policy = _build_policy(config)
    generator = PipelineGenerator(
        templates_dir=config.get("templates_dir", "config/templates")
    )
    azure_client = _build_azure_client(config)

    return AIDevOpsEngineer(
        llm_provider=llm,
        policy_engine=policy,
        pipeline_generator=generator,
        azure_client=azure_client,
    )


def _load_config(path: str) -> dict:
    p = Path(path)
    if p.exists():
        with p.open() as f:
            return yaml.safe_load(f) or {}
    return {}


def _build_llm(config: dict) -> LLMProvider:
    llm_cfg = config.get("llm", {})
    provider = llm_cfg.get("provider", "ollama")

    if provider == "vllm":
        from eaip_platform.llm.vllm_provider import vLLMProvider
        return vLLMProvider(
            base_url=llm_cfg.get("base_url", "http://localhost:8000"),
            model=llm_cfg.get("model", "Qwen/Qwen2.5-Coder-32B-Instruct"),
        )
    elif provider == "openai":
        from eaip_platform.llm.openai_provider import OpenAIProvider
        return OpenAIProvider(
            api_key=llm_cfg.get("api_key") or os.environ.get("OPENAI_API_KEY"),
            model=llm_cfg.get("model", "gpt-4o"),
        )
    else:  # default: ollama
        from eaip_platform.llm.ollama_provider import OllamaProvider
        return OllamaProvider(
            base_url=llm_cfg.get("base_url", "http://localhost:11434"),
            model=llm_cfg.get("model", "qwen2.5-coder:32b"),
        )


def _build_policy(config: dict) -> PolicyEngine:
    engine = PolicyEngine()
    policy_dir = config.get("policy_dir", "config/policies")
    p = Path(policy_dir)
    if p.is_dir() and any(p.glob("*.yml")):
        engine.load_from_directory(p)
    else:
        engine.load_from_dict({})
    return engine


def _build_azure_client(config: dict) -> object | None:
    ado_cfg = config.get("azure_devops", {})
    org_url = ado_cfg.get("organization_url") or os.environ.get("ADO_ORG_URL")
    pat = ado_cfg.get("personal_access_token") or os.environ.get("ADO_PAT")

    if not org_url or not pat:
        return None

    from integrations.azure_devops.client import AzureDevOpsClient
    return AzureDevOpsClient(organization_url=org_url, personal_access_token=pat)
