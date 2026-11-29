# bpm-foundry

This repo uses **azd + Terraform** to provision a Microsoft Foundry environment. Terraform state is kept on local disk.

## What gets provisioned (`infra/`)
| Resource | Name | Notes |
|---|---|---|
| Resource group | `rg-<env>` | |
| Foundry account (AIServices) | `bpmfoundry` | Project management enabled, system-assigned identity |
| Foundry project | `bpmproject1` | System-assigned identity |
| Model: GPT (chat/agents) | `gpt-5.4-mini` | GlobalStandard, 50K TPM |
| Model: judge (evaluations) | `judge-gpt-5.4` (gpt-5.4) | GlobalStandard, 50K TPM |
| Model: embeddings | `text-embedding-3-large` | GlobalStandard, 50K TPM, 3072 dims |
| Azure AI Search | `srch-<env>-<token>` | **Free** tier |
| AI Search connection | `aisearch-<token>` | Project connection, Entra ID auth |
| Cosmos DB for NoSQL | `cosmos-<env>-<token>` | **Free tier**, database `bpmdb` at 1000 RU/s shared, Entra ID only |
| Search index | `bpm-docs` | Created by the post-provision hook; includes a vectorizer that uses the embedding deployment |
| Foundry toolbox | `bpm-search-tools` | Created by the hook; one AI Search tool (the connection plus `bpm-docs`) |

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
azd env set AZURE_LOCATION eastus2
azd env set AZURE_SUBSCRIPTION_ID $(az account show --query id -o tsv)
azd provision              # terraform apply, then infra/scripts/postprovision.sh
azd env get-values         # endpoints, deployment names, toolbox name
# destry resources
azd down --purge --force
```

| Change | Command |
|---|---|
| Preview infra changes | `azd provision --preview` |
| Re-run index/toolbox setup | `azd hooks run postprovision` |
| Tear down | `azd down --purge --force` (`--purge` frees the `bpmfoundry` name from soft delete) |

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
- `bpmfoundry` is a global custom subdomain. After `azd down` without `--purge`, the name stays reserved until the soft-deleted account is purged.
- The toolbox is created once. To change its tools, use `azd ai toolbox connection ...`, which creates a new version, then `azd ai toolbox publish`.

## Terraform state
`infra/provider.tf` uses `backend "local" {}`. azd keeps the state in `.azure/<env>/infra/terraform.tfstate`, which git ignores. Back that folder up if you need to keep the state.

## Note
`src/web` (the old Express app) is no longer wired into `azure.yaml` and is not deployed.
