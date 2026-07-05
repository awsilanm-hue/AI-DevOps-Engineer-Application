"""
Pipeline Planner — AI reasoning task.

Inputs:  RepositoryModel + PolicyModel + target platform
Outputs: PipelinePlan

This is the primary AI reasoning step.
The LLM receives structured context (never raw files) and reasons
about which stages, jobs, and template parameters are appropriate.
"""
from __future__ import annotations
import json
import logging
import re

from engineering.enums import CIPlatform, Language
from engineering.pipeline.models import JobDefinition, PipelinePlan, PipelineStageType, StageDefinition
from engineering.policy.engine import PolicyModel
from engineering.repository.model import RepositoryModel
from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import Message, Role

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are an expert DevOps engineer with 15 years of experience.
Your task is to analyze a repository and produce a structured CI pipeline plan.

You will receive:
1. A Repository Model — structured facts about the repository
2. A Policy Model — organizational engineering standards you MUST follow
3. Target CI platform (Azure DevOps or GitLab)

Rules:
- You MUST follow all organizational policies. Never invent policies.
- You MUST use the company pipeline templates (extends/include pattern only)
- You MUST NOT generate a complete pipeline from scratch
- You MUST include all mandatory stages defined in the policy
- Generate only repository-specific parameters — not full pipeline YAML
- If build-hints are present from the dev team, respect them

Respond ONLY with a valid JSON object matching this schema:
{
  "stages": [
    {"name": "string", "stage_type": "build|test|security_scan|quality|package|publish|deploy|documentation", "depends_on": [], "optional": false}
  ],
  "jobs": [
    {"name": "string", "stage": "string", "script_hints": [], "variables": {}}
  ],
  "template_name": "string",
  "template_parameters": {"key": "value"},
  "rationale": "string explaining the plan decisions",
  "confidence_score": 0.0
}

confidence_score rules:
  0.95+ = fully confident, automatic generation appropriate
  0.70-0.94 = human review required before generation
  <0.70 = refuse generation

Do not include any text outside the JSON object.
"""


class PipelinePlanner:

    def __init__(self, llm_provider: LLMProvider) -> None:
        self._llm = llm_provider

    def plan(
        self,
        repo_model: RepositoryModel,
        policy_model: PolicyModel,
        target_platform: CIPlatform,
    ) -> PipelinePlan:
        user_content = self._build_user_message(repo_model, policy_model, target_platform)
        messages = [
            Message(role=Role.SYSTEM, content=_SYSTEM_PROMPT),
            Message(role=Role.USER, content=user_content),
        ]
        logger.info("Planning pipeline for %s (platform=%s)", repo_model.summary(), target_platform.value)

        response = self._llm.complete(messages=messages, tools=None, max_tokens=2048, temperature=0.1)
        if not response.content:
            raise RuntimeError("LLM returned empty response during pipeline planning")
        return self._parse_plan(response.content)

    def _build_user_message(self, repo: RepositoryModel, policy: PolicyModel, platform: CIPlatform) -> str:
        repo_context: dict = {
            "project_type": repo.project_type.value,
            "primary_language": repo.primary_language.value,
            "build_system": repo.build_system.value,
            "test_framework": repo.test_framework.value if repo.test_framework else None,
            "package_manager": repo.package_manager.value if repo.package_manager else None,
            "is_monorepo": repo.is_monorepo,
            "has_dockerfile": repo.has_dockerfile,
            "has_existing_ci": repo.has_existing_ci,
            "confidence_score": repo.confidence_score,
            "classification_notes": repo.classification_notes,
        }
        if repo.primary_language == Language.CPP:
            repo_context.update({
                "cmake_version": repo.cmake_version,
                "has_cmake_presets": repo.has_cmake_presets,
                "compiler": repo.compiler.value if repo.compiler else None,
                "has_vcpkg_manifest": repo.has_vcpkg_manifest,
            })
        if repo.build_hints:
            repo_context["build_hints_from_dev_team"] = repo.build_hints

        return (
            f"Target CI platform: {platform.value}\n\n"
            f"Repository Model:\n{json.dumps(repo_context, indent=2)}\n\n"
            f"{policy.to_llm_context()}\n\n"
            "Produce the pipeline plan JSON now."
        )

    def _parse_plan(self, content: str) -> PipelinePlan:
        cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", content).strip()
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"LLM returned invalid JSON: {exc}\nContent: {cleaned[:500]}")

        stages = [
            StageDefinition(
                name=s["name"],
                stage_type=PipelineStageType(s.get("stage_type", "build")),
                depends_on=s.get("depends_on", []),
                optional=s.get("optional", False),
            )
            for s in data.get("stages", [])
        ]
        jobs = [
            JobDefinition(
                name=j["name"],
                stage=j["stage"],
                script_hints=j.get("script_hints", []),
                variables=j.get("variables", {}),
                artifacts=j.get("artifacts", []),
            )
            for j in data.get("jobs", [])
        ]
        plan = PipelinePlan(
            stages=stages,
            jobs=jobs,
            template_name=data.get("template_name", "company-default"),
            template_parameters=data.get("template_parameters", {}),
            rationale=data.get("rationale", ""),
            confidence_score=float(data.get("confidence_score", 0.5)),
        )
        logger.info(
            "Pipeline plan: template=%s stages=%d confidence=%.0f%%",
            plan.template_name, len(plan.stages), plan.confidence_score * 100,
        )
        return plan
