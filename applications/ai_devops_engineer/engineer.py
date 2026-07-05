"""
AI DevOps Engineer — top-level application orchestrator.

Implements the full Azure DevOps workflow:
  1.  Read dev team repo (develop branch, read-only)
  2.  Repository intelligence + pipeline planning
  3.  Ensure mirrored repo exists in AI_DevOps project
  4.  Create ai-devops branch in mirrored repo
  5.  Generate pipeline YAML + commit to ai-devops branch
  6.  Register pipeline definition pointing at ai-devops branch
  7.  Trigger pipeline run
  8.  Poll for result
  9.  If failed: fetch build log → AI reasons → commits fix → retry (bounded)
  10. If succeeded: open PR ai-devops → main in AI_DevOps mirrored repo
  11. Pipeline live (pending DevOps team approval of PR)

Integration points with dev team repo:
  - Read-only access to the repo for discovery
  - May read .eaip/build-hints.yml
  - May write ONLY to .eaip/build-hints.yml (if the AI determines hints need updating)
  - Everything else lives in AI_DevOps
"""
from __future__ import annotations
import logging
import textwrap
import uuid
from dataclasses import dataclass, field

from engineering.enums import CIPlatform
from engineering.pipeline.generator import PipelineGenerator
from engineering.pipeline.models import GeneratedPipeline, PipelinePlan
from engineering.pipeline.planner import PipelinePlanner
from engineering.pipeline.validator import PipelineValidator
from engineering.policy.engine import PolicyEngine
from engineering.repository.classifier import RepositoryClassifier
from engineering.repository.discovery import RepositoryDiscovery
from engineering.repository.model import RepositoryModel
from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import AgentStatus
from integrations.azure_devops.client import (
    AzureDevOpsClient,
    AzurePullRequest,
    BuildResult,
)

logger = logging.getLogger(__name__)

AI_DEVOPS_BRANCH = "ai-devops"
PIPELINE_YAML_PATH = "/azure-pipelines.yml"
MAX_BUILD_RETRIES = 3
MAX_VALIDATION_RETRIES = 3


@dataclass
class PipelineResult:
    status: str
    repo_model: RepositoryModel | None = None
    plan: PipelinePlan | None = None
    pipeline: GeneratedPipeline | None = None
    pull_request: AzurePullRequest | None = None
    error_message: str | None = None
    migration_recommendations: list[str] = field(default_factory=list)
    build_attempts: int = 0
    run_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])

    @property
    def succeeded(self) -> bool:
        return self.status == AgentStatus.SUCCESS.value

    @property
    def needs_human(self) -> bool:
        return self.status == AgentStatus.NEEDS_HUMAN.value


class AIDevOpsEngineer:
    """
    Orchestrates the full pipeline creation workflow.
    Constructor injection only — all dependencies explicit.
    """

    def __init__(
        self,
        llm_provider: LLMProvider,
        policy_engine: PolicyEngine,
        pipeline_generator: PipelineGenerator,
        azure_client: AzureDevOpsClient | None = None,
    ) -> None:
        self._llm = llm_provider
        self._policy = policy_engine
        self._generator = pipeline_generator
        self._azure = azure_client

        self._discovery = RepositoryDiscovery()
        self._classifier = RepositoryClassifier()
        self._planner = PipelinePlanner(llm_provider)
        self._validator = PipelineValidator()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_pipeline(
        self,
        repo_url: str,
        branch: str = "develop",
        target_platform: CIPlatform = CIPlatform.AZURE_DEVOPS,
        devops_project: str = "AI_DevOps",
        dry_run: bool = False,
    ) -> PipelineResult:
        """
        Full end-to-end pipeline creation workflow.

        Args:
            repo_url:        Dev team repo URL (read-only access)
            branch:          Branch to analyze (default: develop, git-flow)
            target_platform: CI platform (v1: Azure DevOps only)
            devops_project:  AI_DevOps project name in the DevOps collection
            dry_run:         Generate but do not push to Azure DevOps
        """
        logger.info("=== AI DevOps Engineer starting ===")
        logger.info("repo=%s branch=%s platform=%s dry_run=%s", repo_url, branch, target_platform.value, dry_run)

        # Step 1–2: Repository intelligence
        logger.info("Step 1/10: Repository discovery and classification")
        try:
            repo_model = self._analyze_repository(repo_url, branch)
        except Exception as exc:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                error_message=f"Repository discovery failed: {exc}",
            )

        # Step 3: Support and confidence checks
        logger.info("Step 2/10: Support and confidence check (%s)", repo_model.summary())
        if not repo_model.is_supported():
            return PipelineResult(
                status=AgentStatus.UNSUPPORTED.value,
                repo_model=repo_model,
                error_message=repo_model.unsupported_reason,
                migration_recommendations=self._migration_recommendations(repo_model),
            )
        if repo_model.should_refuse():
            return PipelineResult(
                status=AgentStatus.NEEDS_HUMAN.value,
                repo_model=repo_model,
                error_message=f"Classification confidence {repo_model.confidence_score:.0%} is below 70% threshold",
                migration_recommendations=self._migration_recommendations(repo_model),
            )

        # Step 4: Load policy
        logger.info("Step 3/10: Loading organizational policy")
        policy_model = self._policy.get_model()

        # Step 5: AI pipeline planning
        logger.info("Step 4/10: AI pipeline planning")
        try:
            plan = self._planner.plan(repo_model, policy_model, target_platform)
        except Exception as exc:
            logger.exception("Pipeline planning failed")
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                error_message=f"Pipeline planning error: {exc}",
            )

        # Step 6: Confidence gate on plan
        if plan.should_refuse():
            return PipelineResult(
                status=AgentStatus.NEEDS_HUMAN.value,
                repo_model=repo_model,
                plan=plan,
                error_message=f"Planner confidence {plan.confidence_score:.0%} is below 70% threshold",
            )
        if plan.requires_human_review():
            logger.info("Plan requires human review (confidence=%.0f%%)", plan.confidence_score * 100)
            return PipelineResult(
                status=AgentStatus.NEEDS_HUMAN.value,
                repo_model=repo_model,
                plan=plan,
                error_message=(
                    f"Confidence {plan.confidence_score:.0%} requires human approval. "
                    "Review the plan and call approve_plan() to proceed."
                ),
            )

        # Step 7–8: Generate and validate YAML
        logger.info("Step 5/10: Generating and validating pipeline YAML")
        pipeline = self._generate_and_validate(plan, policy_model, target_platform)
        if pipeline is None:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                error_message=f"Pipeline validation failed after {MAX_VALIDATION_RETRIES} retries",
            )

        if dry_run:
            logger.info("Dry run complete — pipeline YAML generated but not pushed")
            return PipelineResult(
                status=AgentStatus.SUCCESS.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
            )

        # Steps 9–10: Azure DevOps workflow
        return self._azure_devops_workflow(
            repo_url=repo_url,
            repo_model=repo_model,
            plan=plan,
            pipeline=pipeline,
            policy_model=policy_model,
            devops_project=devops_project,
            target_platform=target_platform,
        )

    def approve_plan(
        self,
        plan: PipelinePlan,
        repo_model: RepositoryModel,
        target_platform: CIPlatform = CIPlatform.AZURE_DEVOPS,
        devops_project: str = "AI_DevOps",
        dry_run: bool = False,
    ) -> PipelineResult:
        """
        Called after human has reviewed and approved a plan.
        Continues from Step 7 (generation).
        """
        logger.info("Human-approved plan received — proceeding to generation")
        policy_model = self._policy.get_model()

        pipeline = self._generate_and_validate(plan, policy_model, target_platform)
        if pipeline is None:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                error_message=f"Pipeline validation failed after {MAX_VALIDATION_RETRIES} retries",
            )

        if dry_run:
            return PipelineResult(
                status=AgentStatus.SUCCESS.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
            )

        return self._azure_devops_workflow(
            repo_url=repo_model.repo_url,
            repo_model=repo_model,
            plan=plan,
            pipeline=pipeline,
            policy_model=policy_model,
            devops_project=devops_project,
            target_platform=target_platform,
        )

    # ------------------------------------------------------------------
    # Azure DevOps workflow (Steps 9–11)
    # ------------------------------------------------------------------

    def _azure_devops_workflow(
        self,
        repo_url: str,
        repo_model: RepositoryModel,
        plan: PipelinePlan,
        pipeline: GeneratedPipeline,
        policy_model,
        devops_project: str,
        target_platform: CIPlatform,
    ) -> PipelineResult:
        if self._azure is None:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
                error_message="Azure DevOps client not configured",
            )

        # Derive the mirrored repo name from the dev team repo URL
        repo_name = self._repo_name_from_url(repo_url)

        # Step 9a: Ensure mirrored repo exists in AI_DevOps
        logger.info("Step 6/10: Ensuring mirrored repo '%s' in %s", repo_name, devops_project)
        try:
            mirrored_repo = self._azure.ensure_repository(devops_project, repo_name)
        except Exception as exc:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                error_message=f"Failed to ensure mirrored repo: {exc}",
            )

        # Step 9b: Create ai-devops branch
        logger.info("Step 7/10: Creating '%s' branch in mirrored repo", AI_DEVOPS_BRANCH)
        try:
            existing_branch = self._azure.get_branch(devops_project, repo_name, AI_DEVOPS_BRANCH)
            if not existing_branch:
                self._azure.create_branch(devops_project, repo_name, AI_DEVOPS_BRANCH, from_branch="main")
        except Exception as exc:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                error_message=f"Failed to create {AI_DEVOPS_BRANCH} branch: {exc}",
            )

        # Step 9c: Commit pipeline YAML to ai-devops branch
        logger.info("Step 8/10: Committing pipeline YAML to %s branch", AI_DEVOPS_BRANCH)
        try:
            self._azure.commit_files(
                project=devops_project,
                repo_name=repo_name,
                branch=AI_DEVOPS_BRANCH,
                files={PIPELINE_YAML_PATH: pipeline.yaml_content},
                commit_message="ci: generate pipeline [AI DevOps Engineer]",
            )
        except Exception as exc:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
                error_message=f"Failed to commit pipeline YAML: {exc}",
            )

        # Step 9d: Register pipeline definition
        logger.info("Step 9/10: Registering pipeline definition in Azure DevOps")
        pipeline_name = f"{repo_name}-ci"
        try:
            ado_pipeline = self._azure.get_pipeline(devops_project, pipeline_name)
            if not ado_pipeline:
                ado_pipeline = self._azure.create_pipeline(
                    project=devops_project,
                    name=pipeline_name,
                    yaml_path=PIPELINE_YAML_PATH,
                    repo_id=mirrored_repo.id,
                    branch=AI_DEVOPS_BRANCH,
                )
        except Exception as exc:
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
                error_message=f"Failed to register pipeline: {exc}",
            )

        # Step 9e–9f: Trigger, poll, and retry on failure (build feedback loop)
        logger.info("Step 10/10: Build feedback loop (max %d attempts)", MAX_BUILD_RETRIES)
        build_attempts = 0
        for attempt in range(1, MAX_BUILD_RETRIES + 1):
            build_attempts = attempt
            logger.info("Build attempt %d/%d", attempt, MAX_BUILD_RETRIES)

            try:
                run = self._azure.trigger_run(
                    project=devops_project,
                    pipeline_id=ado_pipeline.id,
                    branch=AI_DEVOPS_BRANCH,
                    variables={"devTeamRepo": repo_url},
                )
                completed = self._azure.poll_run_result(
                    project=devops_project,
                    pipeline_id=ado_pipeline.id,
                    run_id=run.id,
                    timeout_seconds=600,
                )
            except TimeoutError as exc:
                return PipelineResult(
                    status=AgentStatus.TIMEOUT.value,
                    repo_model=repo_model,
                    plan=plan,
                    pipeline=pipeline,
                    error_message=str(exc),
                    build_attempts=build_attempts,
                )
            except Exception as exc:
                return PipelineResult(
                    status=AgentStatus.FAILED.value,
                    repo_model=repo_model,
                    plan=plan,
                    pipeline=pipeline,
                    error_message=f"Build trigger/poll error: {exc}",
                    build_attempts=build_attempts,
                )

            if completed.result == BuildResult.SUCCEEDED:
                logger.info("Build succeeded on attempt %d", attempt)
                break

            if attempt == MAX_BUILD_RETRIES:
                logger.error("Build failed after %d attempts", MAX_BUILD_RETRIES)
                return PipelineResult(
                    status=AgentStatus.FAILED.value,
                    repo_model=repo_model,
                    plan=plan,
                    pipeline=pipeline,
                    error_message=f"Build failed after {MAX_BUILD_RETRIES} attempts",
                    build_attempts=build_attempts,
                )

            # Fetch log and let AI reason about the fix
            logger.info("Build failed — fetching log and reasoning about fix")
            try:
                build_log = self._azure.get_build_log(devops_project, run.id)
                fix_committed = self._reason_and_fix(
                    build_log=build_log,
                    repo_model=repo_model,
                    plan=plan,
                    pipeline=pipeline,
                    devops_project=devops_project,
                    repo_name=repo_name,
                    policy_model=policy_model,
                    target_platform=target_platform,
                )
                if not fix_committed:
                    return PipelineResult(
                        status=AgentStatus.NEEDS_HUMAN.value,
                        repo_model=repo_model,
                        plan=plan,
                        pipeline=pipeline,
                        error_message="Build failed and AI could not determine a fix — human review required",
                        build_attempts=build_attempts,
                    )
            except Exception as exc:
                logger.exception("Error during build log reasoning")
                return PipelineResult(
                    status=AgentStatus.FAILED.value,
                    repo_model=repo_model,
                    plan=plan,
                    pipeline=pipeline,
                    error_message=f"Build log reasoning error: {exc}",
                    build_attempts=build_attempts,
                )

        # Step 10: Open PR ai-devops → main
        logger.info("Opening PR: %s → main in %s/%s", AI_DEVOPS_BRANCH, devops_project, repo_name)
        try:
            pr_description = self._build_pr_description(repo_model, plan, pipeline, build_attempts)
            pull_request = self._azure.create_pull_request(
                project=devops_project,
                repo_name=repo_name,
                source_branch=AI_DEVOPS_BRANCH,
                target_branch="main",
                title=f"CI: Generated pipeline for {repo_name}",
                description=pr_description,
            )
        except Exception as exc:
            logger.exception("Failed to create PR")
            return PipelineResult(
                status=AgentStatus.FAILED.value,
                repo_model=repo_model,
                plan=plan,
                pipeline=pipeline,
                error_message=f"Failed to create PR: {exc}",
                build_attempts=build_attempts,
            )

        logger.info("=== Pipeline creation complete. PR #%d pending DevOps review. ===", pull_request.id)
        return PipelineResult(
            status=AgentStatus.SUCCESS.value,
            repo_model=repo_model,
            plan=plan,
            pipeline=pipeline,
            pull_request=pull_request,
            build_attempts=build_attempts,
        )

    # ------------------------------------------------------------------
    # Build log feedback loop
    # ------------------------------------------------------------------

    def _reason_and_fix(
        self,
        build_log: str,
        repo_model: RepositoryModel,
        plan: PipelinePlan,
        pipeline: GeneratedPipeline,
        devops_project: str,
        repo_name: str,
        policy_model,
        target_platform: CIPlatform,
    ) -> bool:
        """
        Ask the LLM to reason about the build failure and produce a corrected pipeline.
        Returns True if a fix was committed, False if the AI couldn't determine a fix.
        """
        from eaip_platform.types import Message, Role

        system = textwrap.dedent("""
            You are an expert DevOps engineer analyzing a CI pipeline build failure.
            You will receive:
            1. The current pipeline YAML that failed
            2. The build log showing the error
            3. The repository classification

            Your task is to identify the root cause and produce a corrected pipeline YAML.

            Rules:
            - Keep the extends/template structure intact
            - Only change template parameters or add variables to fix the specific error
            - Respond with ONLY the corrected YAML content — no explanation, no code fences
            - If you cannot determine a fix, respond with exactly: CANNOT_FIX
        """).strip()

        user = (
            f"CURRENT PIPELINE YAML:\n{pipeline.yaml_content}\n\n"
            f"BUILD LOG:\n{build_log}\n\n"
            f"REPOSITORY: {repo_model.summary()}\n\n"
            "Produce the corrected pipeline YAML:"
        )

        messages = [
            Message(role=Role.SYSTEM, content=system),
            Message(role=Role.USER, content=user),
        ]

        response = self._llm.complete(messages=messages, tools=None, max_tokens=2048, temperature=0.1)

        if not response.content or response.content.strip() == "CANNOT_FIX":
            logger.warning("LLM could not determine a fix for the build failure")
            return False

        corrected_yaml = response.content.strip()
        # Strip any accidental code fences
        import re
        corrected_yaml = re.sub(r"```(?:yaml)?\s*|\s*```", "", corrected_yaml).strip()

        # Update the pipeline object
        pipeline.yaml_content = corrected_yaml

        # Commit the fix
        self._azure.commit_files(
            project=devops_project,
            repo_name=repo_name,
            branch=AI_DEVOPS_BRANCH,
            files={PIPELINE_YAML_PATH: corrected_yaml},
            commit_message="ci: fix pipeline based on build log analysis [AI DevOps Engineer]",
        )
        logger.info("Committed pipeline fix to %s branch", AI_DEVOPS_BRANCH)
        return True

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _analyze_repository(self, repo_url: str, branch: str) -> RepositoryModel:
        discovery = self._discovery.discover(repo_url, branch)
        return self._classifier.classify(discovery)

    def _generate_and_validate(self, plan, policy_model, platform) -> GeneratedPipeline | None:
        for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
            logger.info("Validation attempt %d/%d", attempt, MAX_VALIDATION_RETRIES)
            pipeline = self._generator.generate(plan, platform)
            validation = self._validator.validate(pipeline, policy_model)
            if validation.is_valid:
                return pipeline
            logger.warning("Validation failed (attempt %d): %s", attempt, "; ".join(validation.errors))
        return None

    def _repo_name_from_url(self, repo_url: str) -> str:
        """Extract repository name from URL. e.g. .../payment-service → payment-service"""
        name = repo_url.rstrip("/").split("/")[-1]
        if name.endswith(".git"):
            name = name[:-4]
        return name

    def _build_pr_description(
        self,
        repo_model: RepositoryModel,
        plan: PipelinePlan,
        pipeline: GeneratedPipeline,
        build_attempts: int,
    ) -> str:
        return textwrap.dedent(f"""
            ## AI-Generated CI Pipeline

            This PR was created automatically by the Enterprise AI Engineering Platform.

            ### Repository
            - **URL**: {repo_model.repo_url}
            - **Branch analyzed**: {repo_model.branch}
            - **Classification**: {repo_model.summary()}

            ### Pipeline
            - **Template used**: {pipeline.template_used}
            - **Stages**: {', '.join(plan.stage_names())}
            - **Build attempts before success**: {build_attempts}

            ### AI Rationale
            {plan.rationale}

            ### Classification notes
            {chr(10).join(f'- {n}' for n in repo_model.classification_notes)}

            ---
            *Review the pipeline YAML and merge when satisfied.*
            *After merge, the pipeline will reference the `main` branch of this repo.*
        """).strip()

    def _migration_recommendations(self, repo_model: RepositoryModel) -> list[str]:
        from engineering.enums import Language, BuildSystem
        recs = []
        if repo_model.primary_language == Language.CPP:
            recs.append("Migrate build system to CMake with CMakePresets.json")
            recs.append("Add Conan or vcpkg package manager manifest")
            recs.append("Ensure project targets Linux (the supported platform)")
        if repo_model.build_system == BuildSystem.UNKNOWN:
            recs.append("Add a recognized build configuration file (CMakeLists.txt, pom.xml, etc.)")
        if not recs:
            recs.append("Repository technology is outside v1 supported scope. Contact the DevOps team.")
        return recs
