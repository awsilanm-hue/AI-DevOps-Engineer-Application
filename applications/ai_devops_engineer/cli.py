"""
CLI entry point for the AI DevOps Engineer.

Usage:
    eaip create-pipeline --repo <url> [options]
    eaip --help

The CLI is intentionally thin — it only:
  1. Parses arguments
  2. Calls build_engineer() to wire dependencies
  3. Calls create_pipeline() on the engineer
  4. Prints the result

No business logic lives here.
When a REST API is added in Phase 2, it will call the same build_engineer() function.
"""
from __future__ import annotations
import argparse
import json
import sys
import textwrap

from applications.ai_devops_engineer.bootstrap import build_engineer
from engineering.enums import CIPlatform


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="eaip",
        description="Enterprise AI Engineering Platform — AI DevOps Engineer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent("""
            Examples:
              # Analyze a repo and generate pipeline (dry run — no push)
              eaip create-pipeline --repo https://dev.azure.com/org/team/_git/payment-service --dry-run

              # Full run: analyze, generate, commit, build, open PR
              eaip create-pipeline --repo https://dev.azure.com/org/team/_git/payment-service

              # Use a specific config file
              eaip create-pipeline --repo <url> --config /etc/eaip/config.yml

              # Specify a different branch (default is develop)
              eaip create-pipeline --repo <url> --branch feature/my-feature
        """),
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- create-pipeline command ---
    cp = subparsers.add_parser(
        "create-pipeline",
        help="Analyze a repository and create a CI pipeline",
    )
    cp.add_argument(
        "--repo",
        required=True,
        metavar="URL",
        help="Dev team repository URL (e.g. https://dev.azure.com/org/project/_git/repo)",
    )
    cp.add_argument(
        "--branch",
        default="develop",
        metavar="BRANCH",
        help="Branch to analyze (default: develop)",
    )
    cp.add_argument(
        "--platform",
        default="azure_devops",
        choices=["azure_devops"],
        help="CI platform (default: azure_devops)",
    )
    cp.add_argument(
        "--devops-project",
        default="AI_DevOps",
        metavar="PROJECT",
        help="Azure DevOps project for pipeline definitions (default: AI_DevOps)",
    )
    cp.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="Path to EAIP config file (default: config/eaip.yml)",
    )
    cp.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate pipeline YAML but do not push to Azure DevOps",
    )
    cp.add_argument(
        "--output-json",
        action="store_true",
        help="Output result as JSON",
    )

    args = parser.parse_args()

    if args.command == "create-pipeline":
        _run_create_pipeline(args)


def _run_create_pipeline(args: argparse.Namespace) -> None:
    engineer = build_engineer(config_path=args.config)

    print(f"\n🔍  Analyzing repository: {args.repo}")
    print(f"    Branch: {args.branch}")
    print(f"    Platform: {args.platform}")
    if args.dry_run:
        print("    Mode: DRY RUN (no changes will be pushed)")
    print()

    result = engineer.create_pipeline(
        repo_url=args.repo,
        branch=args.branch,
        target_platform=CIPlatform(args.platform),
        devops_project=args.devops_project,
        dry_run=args.dry_run,
    )

    if args.output_json:
        output = {
            "status": result.status,
            "error_message": result.error_message,
            "build_attempts": result.build_attempts,
        }
        if result.repo_model:
            output["repo_summary"] = result.repo_model.summary()
        if result.plan:
            output["template"] = result.plan.template_name
            output["stages"] = result.plan.stage_names()
            output["confidence"] = result.plan.confidence_score
        if result.pull_request:
            output["pull_request_id"] = result.pull_request.id
            output["pull_request_url"] = result.pull_request.url
        if result.migration_recommendations:
            output["migration_recommendations"] = result.migration_recommendations
        print(json.dumps(output, indent=2))
        sys.exit(0 if result.succeeded else 1)

    # Human-readable output
    _print_result(result)
    sys.exit(0 if result.succeeded else 1)


def _print_result(result) -> None:
    status_icon = {
        "SUCCESS": "✅",
        "FAILED": "❌",
        "NEEDS_HUMAN": "👤",
        "UNSUPPORTED": "⚠️",
        "TIMEOUT": "⏱️",
        "RESOURCE_LIMIT": "⚠️",
    }.get(result.status, "❓")

    print(f"{status_icon}  Status: {result.status}")

    if result.repo_model:
        print(f"\n📦  Repository: {result.repo_model.summary()}")
        if result.repo_model.classification_notes:
            for note in result.repo_model.classification_notes[:5]:
                print(f"    • {note}")

    if result.plan:
        print(f"\n📋  Pipeline plan:")
        print(f"    Template:    {result.plan.template_name}")
        print(f"    Stages:      {', '.join(result.plan.stage_names())}")
        print(f"    Confidence:  {result.plan.confidence_score:.0%}")
        if result.plan.rationale:
            print(f"    Rationale:   {result.plan.rationale[:120]}...")

    if result.pipeline:
        print(f"\n📄  Generated pipeline ({len(result.pipeline.yaml_content)} chars)")
        if result.build_attempts > 0:
            print(f"    Build attempts: {result.build_attempts}")

    if result.pull_request:
        print(f"\n🔀  Pull Request #{result.pull_request.id} created")
        print(f"    {result.pull_request.source_branch} → {result.pull_request.target_branch}")
        print(f"    Awaiting DevOps team review and approval.")

    if result.error_message:
        print(f"\n⚠️   {result.error_message}")

    if result.migration_recommendations:
        print("\n💡  Migration recommendations:")
        for rec in result.migration_recommendations:
            print(f"    • {rec}")

    print()


if __name__ == "__main__":
    main()
