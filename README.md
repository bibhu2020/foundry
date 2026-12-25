# bpm-foundry

This repo uses **azd + Terraform** to provision a Microsoft Foundry environment. Terraform state is kept on local disk.

## What gets provisioned (`infra/`)
| Resource | Name | Notes |
|---|---|---|
| Resource group | `foundry-<env>` | |
| Foundry account (AIServices) | `bmfoundrydev` | Project management enabled, system-assigned identity |
| Foundry project | `bmproject1` | System-assigned identity |
| Model: GPT (chat/agents) | `gpt-5.4-mini` | GlobalStandard, 50K TPM |
| Model: judge (evaluations) | `judge-gpt-5.4` (gpt-5.4) | GlobalStandard, 50K TPM |
| Model: embeddings | `text-embedding-3-large` | GlobalStandard, 50K TPM, 3072 dims |
| Azure AI Search | `srch-<env>-<token>` | **Free** tier |
| AI Search connection | `aisearch-<token>` | Project connection, Entra ID auth |
| Cosmos DB for NoSQL | `cosmos-<env>-<token>` | **Free tier**, database `bpmdb` at 1000 RU/s shared, Entra ID only |

RBAC:
- The project identity gets *Search Index Data Reader* and *Search Service Contributor* on Search, and *Cosmos DB Built-in Data Contributor* on Cosmos DB.
- The deploying user gets *Azure AI User* on Foundry, *Search Service Contributor* and *Search Index Data Contributor* on Search, and Cosmos DB data contributor.

Model names, versions, and capacities can be changed in `infra/variables.tf`.

## Prerequisites
- azd ≥ 1.10 with the `microsoft.foundry` extension (`azd extension install microsoft.foundry`)
- Terraform ≥ 1.6, Azure CLI, Python 3, curl
- `az login` and `azd auth login`

## Deploy
```bash
azd env new dev            # skip if it already exists
azd env set AZURE_LOCATION eastus
azd env set AZURE_SUBSCRIPTION_ID $(az account show --query id -o tsv)
azd provision              # terraform apply
azd env get-values         # endpoints and deployment names
# destry resources
azd down --purge --force
```

| Change | Command |
|---|---|
| Preview infra changes | `azd provision --preview` |
| Tear down | `azd down --force` (Terraform purges the soft-deleted `bmfoundrydev` account itself; `--purge` is harmless) |

## Agent workflows

After provisioning, sign in with `az login` and set `FOUNDRY_PROJECT_ENDPOINT` in the root `.env` file. The evaluation scripts use the `judge-gpt-5.4` deployment by default; set `FOUNDRY_JUDGE_MODEL_DEPLOYMENT` in `.env` to override it.

Choose an agent folder:

| Folder | Agent |
|---|---|
| `01.docs-helper-prompt` | `doc-helper` |
| `02.docs-helper-hosted` | `docs-helper-hosted` |
| `03.docs-helper-workflow` | `docs-helper-workflow` |
| `04.docs-helper-langgraph` | `docs-helper-workflow-langgraph` |

From the repository root, set `AGENT_DIR` to one of the folders above and run the desired command:

```bash
AGENT_DIR=agents/01.docs-helper-prompt

uv run --locked python "$AGENT_DIR/scripts/register.py"
uv run --locked python "$AGENT_DIR/scripts/smoke_test.py"
uv run --locked python "$AGENT_DIR/scripts/evaluation.py"
uv run --locked python "$AGENT_DIR/scripts/unregister.py"
```

Register before smoke testing or evaluating. Unregister deletes the agent from the Foundry project.

## Limits and caveats
- **One free AI Search service and one free-tier Cosmos DB account per subscription.** Provisioning fails if either already exists in the subscription.
- Free AI Search: 50 MB storage, 3 indexes, no SLA, no semantic ranker, no managed identity. Because it has no managed identity, the index vectorizer stores a Foundry account key. For that reason, local (key) auth stays enabled on the Foundry account.
- `bmfoundrydev` is a global custom subdomain. Azure soft-deletes Foundry accounts, and restoring one brings back stale Agent Service state (agent calls then fail with `Project not found`). So Terraform never restores: `terraform_data.foundry_soft_delete_guard` (in `infra/scripts/foundry_guard.sh`) purges any soft-deleted account with the same name before creating it, and purges the account right after destroying it. **Purging is permanent.** Anything left in a soft-deleted account with that name cannot be recovered.
- `terraform_data.agent_service_ready` makes `azd provision` wait (up to 15 min) until the project's Agent Service answers, and fails if it never does. It needs `az` and `curl` on the machine running azd.
- The toolbox is created once. To change its tools, use `azd ai toolbox connection ...`, which creates a new version, then `azd ai toolbox publish`.

## Terraform state
`infra/provider.tf` uses `backend "local" {}`. azd keeps the state in `.azure/<env>/infra/terraform.tfstate`, which git ignores. Back that folder up if you need to keep the state.

## Note
`src/web` (the old Express app) is no longer wired into `azure.yaml` and is not deployed.
