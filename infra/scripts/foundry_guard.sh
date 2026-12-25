#!/usr/bin/env bash
# Lifecycle helpers for the Foundry account, called from Terraform local-exec.
#
#   purge-deleted <subscription> <location> <account-name> [wait-seconds]
#       Permanently purges a soft-deleted Cognitive Services account with this name,
#       if one exists. Called before the account is created (so Azure never "restores"
#       an old account and its stale Agent Service state) and after it is destroyed
#       (so the name is freed right away). wait-seconds > 0 keeps looking for that long,
#       because a deleted account takes a moment to show up in the soft-deleted list.
#
#   wait-agents <project-endpoint> [timeout-seconds]
#       Polls the project's Agent Service until it answers 200, so provisioning fails
#       loudly instead of agents scripts failing later with "Project not found".
set -euo pipefail

cmd="${1:?usage: foundry_guard.sh purge-deleted|wait-agents ...}"
shift

case "$cmd" in
  purge-deleted)
    sub="${1:?subscription}"; loc="${2:?location}"; name="${3:?account name}"; wait="${4:-0}"
    deadline=$(( $(date +%s) + wait ))
    while :; do
      # id: /subscriptions/<sub>/providers/Microsoft.CognitiveServices/locations/<loc>/resourceGroups/<rg>/deletedAccounts/<name>
      id="$(az cognitiveservices account list-deleted --subscription "$sub" \
              --query "[?name=='${name}' && location=='${loc}'].id | [0]" -o tsv 2>/dev/null || true)"
      if [[ -n "$id" ]]; then
        rg="$(sed -E 's#.*/resourceGroups/([^/]+)/.*#\1#' <<<"$id")"
        echo "Purging soft-deleted Foundry account '${name}' (resource group '${rg}', ${loc})"
        az cognitiveservices account purge --subscription "$sub" \
          --location "$loc" --resource-group "$rg" --name "$name"
        echo "Purged '${name}'."
        break
      fi
      if (( $(date +%s) >= deadline )); then
        echo "No soft-deleted Foundry account named '${name}' in ${loc}; nothing to purge."
        break
      fi
      sleep 10
    done
    # Before create only (wait=0): the subdomain is global across all Azure tenants,
    # so fail early with a clear message if someone else already owns it.
    if (( wait == 0 )); then
      avail="$(az rest --method post \
        --url "https://management.azure.com/subscriptions/${sub}/providers/Microsoft.CognitiveServices/checkDomainAvailability?api-version=2024-10-01" \
        --body "{\"subdomainName\":\"${name}\",\"type\":\"Microsoft.CognitiveServices/accounts\",\"kind\":\"AIServices\"}" \
        --query isSubdomainAvailable -o tsv)"
      if [[ "$avail" != "true" ]]; then
        echo "The subdomain '${name}' is already used by an account outside this subscription." >&2
        echo "Pick another name: set foundry_name in infra/variables.tf." >&2
        exit 1
      fi
      echo "Subdomain '${name}' is available."
    fi
    ;;

  wait-agents)
    endpoint="${1:?project endpoint}"; timeout="${2:-900}"
    deadline=$(( $(date +%s) + timeout ))
    attempt=0
    while :; do
      attempt=$((attempt + 1))
      token="$(az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv)"
      body="$(mktemp)"
      code="$(curl -sS -o "$body" -w '%{http_code}' \
                -H "Authorization: Bearer ${token}" \
                "${endpoint}/agents?api-version=v1" || echo 000)"
      msg="$(cut -c1-200 "$body")"; rm -f "$body"
      if [[ "$code" == "200" ]]; then
        echo "Agent Service is ready for ${endpoint} (attempt ${attempt})."
        exit 0
      fi
      # 404 "Project not found" = Agent Service not set up for the project yet;
      # 401/403 = the new role assignment has not reached the data plane yet.
      if (( $(date +%s) >= deadline )); then
        echo "Agent Service still not ready after ${timeout}s (HTTP ${code}): ${msg}" >&2
        echo "Re-run 'azd provision' to wait again. If it keeps failing, recreate the project." >&2
        exit 1
      fi
      echo "Waiting for Agent Service (HTTP ${code}, attempt ${attempt}): ${msg}"
      sleep 20
    done
    ;;

  *)
    echo "unknown command: $cmd" >&2; exit 2 ;;
esac
