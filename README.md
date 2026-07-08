# AI DevOps Engineer — Enterprise AI Engineering Platform

An on-premises AI application that behaves like an experienced DevOps engineer.
Analyzes software repositories and automatically generates, validates, and configures
CI pipelines in Azure DevOps — following organizational standards, not inventing them.

---

## Documentation

| Document | Description |
|----------|-------------|
| [Architecture Diagrams](docs/architecture-diagrams.html) | Five interactive diagrams: system layers, Azure DevOps workflow, agent runtime loop, policy engine, trigger evolution |
| [Developer Specification](docs/spec.html) | Full architecture and implementation guidelines for developers (21 sections) |

---

## Azure DevOps Workflow

```
Manual trigger (CLI)
    ↓
Read dev team repo (develop branch) — READ ONLY
    ↓
Repository intelligence + pipeline planning (AI)
    ↓
Ensure mirrored repo exists in AI_DevOps project
    ↓
Create ai-devops branch in AI_DevOps/[repo-name]
    ↓
Commit azure-pipelines.yml to ai-devops branch
    ↓
Register pipeline definition (references ai-devops branch)
    ↓
Trigger build → poll result
    ↓ (if failed)
Fetch build log → AI reasons → commit fix → retry (max 3)
    ↓ (if succeeded)
Open PR: ai-devops → main  (DevOps team reviews + merges)
    ↓
Pipeline live — runs against dev team repo / develop branch
```

**Integration boundary rules**
- Pipeline YAML always lives in the **AI_DevOps project**, never in the dev team repo
- Dev team repo is **read-only** except for `.eaip/build-hints.yml`
- While PR is pending, pipeline references `ai-devops` branch
- After PR merge, pipeline references `main` branch

---

## Quick Start

```bash
pip install -e .

# Dry run — no changes pushed
eaip create-pipeline \
  --repo https://dev.azure.com/my-company/my-team/_git/payment-service \
  --branch develop \
  --dry-run

# Full run
eaip create-pipeline \
  --repo https://dev.azure.com/my-company/my-team/_git/payment-service
```

Configure via `config/eaip.yml` or environment variables:
```bash
export ADO_ORG_URL=https://dev.azure.com/my-company
export ADO_PAT=your-personal-access-token
```

---

## Running Tests

```bash
pip install -r requirements.txt
python -m pytest tests/ -v
# 35 tests passing
```

---

## Architecture (summary)

```
eaip_platform/      # AI infrastructure — Agent Runtime, LLM providers, Tool Registry
engineering/        # Domain logic — Repository Intelligence, Policy Engine, Pipeline System
integrations/       # External adapters — Azure DevOps REST client
applications/       # Orchestrator + CLI + Bootstrap
config/             # Organizational policies and pipeline templates
```

**Dependency rule:** layers depend strictly downward. No lower layer imports from a higher layer.
