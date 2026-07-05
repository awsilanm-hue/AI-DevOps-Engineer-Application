# AI DevOps Engineer — Enterprise AI Engineering Platform

An on-premises AI application that behaves like an experienced DevOps engineer.
Analyzes software repositories and automatically generates, validates, and configures
CI pipelines in Azure DevOps — following organizational standards, not inventing them.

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

### Key rules
- Pipeline YAML always lives in **AI_DevOps project**, never in the dev team repo
- Dev team repo is **read-only** except for `.eaip/build-hints.yml`
- While PR is pending, pipeline references `ai-devops` branch
- After PR merge, pipeline references `main` branch

---

## Quick Start

```bash
pip install -e .
eaip create-pipeline --repo https://dev.azure.com/org/team/_git/payment-service --dry-run
```

See full documentation in `docs/`.
