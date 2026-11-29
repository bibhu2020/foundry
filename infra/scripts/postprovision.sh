#!/usr/bin/env bash
# Runs after `azd provision`. azd exports the Terraform outputs as env vars.
#  1. Creates (or updates) the AI Search index, with a vectorizer bound to the
#     Foundry embedding deployment.
#  2. Creates a Foundry toolbox in the project with one AI Search tool that uses
#     the project's AI Search connection and that index.
# Safe to re-run.
set -euo pipefail

: "${AZURE_RESOURCE_GROUP:?}" "${AZURE_AI_ACCOUNT_NAME:?}" "${AZURE_AI_PROJECT_ENDPOINT:?}"
: "${AZURE_OPENAI_ENDPOINT:?}" "${AZURE_AI_EMBEDDING_DEPLOYMENT:?}" "${AZURE_AI_EMBEDDING_MODEL:?}"
: "${AZURE_AI_EMBEDDING_DIMENSIONS:?}" "${AZURE_SEARCH_ENDPOINT:?}" "${AZURE_SEARCH_INDEX_NAME:?}"
: "${AZURE_SEARCH_CONNECTION_NAME:?}" "${AZURE_AI_TOOLBOX_NAME:?}"

SEARCH_API="2025-09-01"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# ---------------------------------------------------------------------------
# 1. Search index
# ---------------------------------------------------------------------------
echo "==> Creating/updating search index '${AZURE_SEARCH_INDEX_NAME}'"

# Free-tier Search has no managed identity, so the query-time vectorizer
# authenticates to the embedding deployment with a Foundry account key.
ai_key="$(az cognitiveservices account keys list \
  -g "$AZURE_RESOURCE_GROUP" -n "$AZURE_AI_ACCOUNT_NAME" --query key1 -o tsv)"

python3 - "$work/index.json" <<PY
import json, os, sys
idx = {
  "name": os.environ["AZURE_SEARCH_INDEX_NAME"],
  "fields": [
    {"name": "id", "type": "Edm.String", "key": True, "filterable": True},
    {"name": "title", "type": "Edm.String", "searchable": True, "retrievable": True},
    {"name": "content", "type": "Edm.String", "searchable": True, "retrievable": True},
    {"name": "source", "type": "Edm.String", "filterable": True, "retrievable": True},
    {"name": "contentVector", "type": "Collection(Edm.Single)", "searchable": True,
     "retrievable": False, "dimensions": int(os.environ["AZURE_AI_EMBEDDING_DIMENSIONS"]),
     "vectorSearchProfile": "default-profile"},
  ],
  "vectorSearch": {
    "algorithms": [{"name": "hnsw", "kind": "hnsw"}],
    "vectorizers": [{
      "name": "foundry-embedding",
      "kind": "azureOpenAI",
      "azureOpenAIParameters": {
        "resourceUri": os.environ["AZURE_OPENAI_ENDPOINT"].rstrip("/"),
        "deploymentId": os.environ["AZURE_AI_EMBEDDING_DEPLOYMENT"],
        "modelName": os.environ["AZURE_AI_EMBEDDING_MODEL"],
        "apiKey": "${ai_key}",
      },
    }],
    "profiles": [{"name": "default-profile", "algorithm": "hnsw", "vectorizer": "foundry-embedding"}],
  },
}
json.dump(idx, open(sys.argv[1], "w"))
PY

# New role assignments can take a few minutes to reach the Search data plane, so retry.
for attempt in $(seq 1 12); do
  token="$(az account get-access-token --resource https://search.azure.com --query accessToken -o tsv)"
  code="$(curl -sS -o "$work/resp.json" -w '%{http_code}' -X PUT \
    "${AZURE_SEARCH_ENDPOINT}/indexes/${AZURE_SEARCH_INDEX_NAME}?api-version=${SEARCH_API}" \
    -H "Authorization: Bearer ${token}" -H "Content-Type: application/json" \
    --data-binary "@$work/index.json")"
  case "$code" in
    200|201|204) echo "    index ready (HTTP $code)"; break ;;
    401|403) echo "    waiting for RBAC to propagate (HTTP $code, attempt $attempt/12)"; sleep 20 ;;
    *) echo "    index create failed (HTTP $code):"; cat "$work/resp.json"; exit 1 ;;
  esac
  [[ $attempt -eq 12 ]] && { echo "    gave up waiting for RBAC"; exit 1; }
done

# ---------------------------------------------------------------------------
# 2. Foundry toolbox with an AI Search tool
# ---------------------------------------------------------------------------
echo "==> Ensuring Foundry toolbox '${AZURE_AI_TOOLBOX_NAME}'"
if azd ai toolbox show "$AZURE_AI_TOOLBOX_NAME" \
     --project-endpoint "$AZURE_AI_PROJECT_ENDPOINT" --no-prompt >/dev/null 2>&1; then
  echo "    toolbox already exists; leaving its versions unchanged"
else
  cat > "$work/toolbox.json" <<JSON
{
  "name": "${AZURE_AI_TOOLBOX_NAME}",
  "description": "Retrieval over the ${AZURE_SEARCH_INDEX_NAME} Azure AI Search index",
  "connections": [
    { "name": "${AZURE_SEARCH_CONNECTION_NAME}", "index": "${AZURE_SEARCH_INDEX_NAME}" }
  ]
}
JSON
  azd ai toolbox create "$AZURE_AI_TOOLBOX_NAME" --from-file "$work/toolbox.json" \
    --project-endpoint "$AZURE_AI_PROJECT_ENDPOINT" --no-prompt
fi

azd ai toolbox show "$AZURE_AI_TOOLBOX_NAME" \
  --project-endpoint "$AZURE_AI_PROJECT_ENDPOINT" --no-prompt || true
