#!/usr/bin/env bash
set -euo pipefail

STATE_FILE="${MOCK_AZ_STATE_FILE:-/tmp/mock-az-rg-state.json}"
KV_STATE_FILE="${MOCK_AZ_KV_STATE_FILE:-/tmp/mock-az-kv-state.json}"
SUBSCRIPTION_ID="00000000-0000-0000-0000-000000000000"
TENANT_ID="00000000-0000-0000-0000-000000000001"

cmd="${1:-}"
subcmd="${2:-}"
shift 2 || true

case "${cmd} ${subcmd}" in
  "account show")
    cat <<EOF
{
  "environmentName": "AzureCloud",
  "id": "${SUBSCRIPTION_ID}",
  "isDefault": true,
  "name": "Mock-Azure-Subscription",
  "state": "Enabled",
  "tenantId": "${TENANT_ID}",
  "user": {
    "name": "mock-user@example.com",
    "type": "user"
  }
}
EOF
    ;;

  "account get-access-token")
    resource="https://management.azure.com/"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --resource) resource="$2"; shift 2 ;;
        *) shift ;;
      esac
    done
    expires_on="$(date -u -v+1H '+%Y-%m-%d %H:%M:%S.%6N' 2>/dev/null || date -u -d '+1 hour' '+%Y-%m-%d %H:%M:%S.%6N')"
    cat <<EOF
{
  "accessToken": "mock-cli-token-for-${MOCK_AZ_PRINCIPAL_ID:-11111111-1111-1111-1111-111111111111}",
  "expiresOn": "${expires_on}",
  "subscription": "${SUBSCRIPTION_ID}",
  "tenant": "${TENANT_ID}",
  "tokenType": "Bearer",
  "resource": "${resource}"
}
EOF
    ;;

  "group create")
    name=""
    location=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name|-n) name="$2"; shift 2 ;;
        --location|-l) location="$2"; shift 2 ;;
        *) shift ;;
      esac
    done
    if [[ -z "${name}" || -z "${location}" ]]; then
      echo "Usage: mock-az.sh group create --name <name> --location <location>" >&2
      exit 1
    fi
    rg_id="/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${name}"
    cat > "${STATE_FILE}" <<EOF
{
  "id": "${rg_id}",
  "location": "${location}",
  "managedBy": null,
  "name": "${name}",
  "properties": {
    "provisioningState": "Succeeded"
  },
  "tags": null,
  "type": "Microsoft.Resources/resourceGroups"
}
EOF
    cat "${STATE_FILE}"
    ;;

  "group show")
    name=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name|-n) name="$2"; shift 2 ;;
        *) shift ;;
      esac
    done
    if [[ ! -f "${STATE_FILE}" ]]; then
      echo "ERROR: (ResourceGroupNotFound) Resource group '${name}' could not be found." >&2
      exit 3
    fi
    cat "${STATE_FILE}"
    ;;

  "group delete")
    name=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name|-n) name="$2"; shift 2 ;;
        --yes|-y) shift ;;
        *) shift ;;
      esac
    done
    if [[ ! -f "${STATE_FILE}" ]]; then
      echo "ERROR: (ResourceGroupNotFound) Resource group '${name}' could not be found." >&2
      exit 3
    fi
    rm -f "${STATE_FILE}"
    echo "Deleted mock resource group '${name}'."
    ;;

  "keyvault create")
    name=""
    rg="rg-inno-mock"
    location="westeurope"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name|-n) name="$2"; shift 2 ;;
        --resource-group|-g) rg="$2"; shift 2 ;;
        --location|-l) location="$2"; shift 2 ;;
        --enable-rbac-authorization) shift 2 ;;
        *) shift ;;
      esac
    done
    if [[ -z "${name}" ]]; then
      echo "Usage: mock-az.sh keyvault create --name <name> [--resource-group <rg>] [--location <loc>]" >&2
      exit 1
    fi
    python3 - "${KV_STATE_FILE}" "${SUBSCRIPTION_ID}" "${TENANT_ID}" "${rg}" "${location}" "${name}" <<'PY'
import json, sys, pathlib
state_file, sub, tenant, rg, loc, name = sys.argv[1:7]
path = pathlib.Path(state_file)
data = json.loads(path.read_text()) if path.exists() else {"vaults": {}}
vault = {
    "id": f"/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.KeyVault/vaults/{name}",
    "name": name,
    "location": loc,
    "resourceGroup": rg,
    "properties": {
        "tenantId": tenant,
        "enableRbacAuthorization": True,
        "vaultUri": f"https://{name}.vault.azure.net/",
    },
    "secrets": data.get("vaults", {}).get(name, {}).get("secrets", {}),
}
data.setdefault("vaults", {})[name] = vault
path.write_text(json.dumps(data, indent=2))
print(json.dumps({k: v for k, v in vault.items() if k != "secrets"}, indent=2))
PY
    ;;

  "keyvault show")
    name=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --name|-n) name="$2"; shift 2 ;;
        *) shift ;;
      esac
    done
    python3 - "${KV_STATE_FILE}" "${name}" <<'PY'
import json, sys, pathlib
state_file, name = sys.argv[1:3]
path = pathlib.Path(state_file)
if not path.exists():
    print(f"ERROR: (VaultNotFound) Key Vault '{name}' not found.", file=sys.stderr)
    sys.exit(3)
data = json.loads(path.read_text())
vault = data.get("vaults", {}).get(name)
if not vault:
    print(f"ERROR: (VaultNotFound) Key Vault '{name}' not found.", file=sys.stderr)
    sys.exit(3)
print(json.dumps({k: v for k, v in vault.items() if k != "secrets"}, indent=2))
PY
    ;;

  "keyvault secret")
    action="${1:-}"
    shift || true
    vault_name=""
    secret_name=""
    secret_value=""
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --vault-name) vault_name="$2"; shift 2 ;;
        --name|-n) secret_name="$2"; shift 2 ;;
        --value) secret_value="$2"; shift 2 ;;
        *) shift ;;
      esac
    done
    python3 - "${KV_STATE_FILE}" "${action}" "${vault_name}" "${secret_name}" "${secret_value}" <<'PY'
import json, sys, pathlib
state_file, action, vault_name, secret_name, secret_value = sys.argv[1:6]
path = pathlib.Path(state_file)
if not path.exists():
    print(f"ERROR: (VaultNotFound) Key Vault '{vault_name}' not found.", file=sys.stderr)
    sys.exit(3)
data = json.loads(path.read_text())
vault = data.get("vaults", {}).get(vault_name)
if not vault:
    print(f"ERROR: (VaultNotFound) Key Vault '{vault_name}' not found.", file=sys.stderr)
    sys.exit(3)
if action == "set":
    if not secret_name:
        print("ERROR: --name is required", file=sys.stderr)
        sys.exit(1)
    secret_obj = {
        "id": f"https://{vault_name}.vault.azure.net/secrets/{secret_name}/1",
        "name": secret_name,
        "value": secret_value,
    }
    vault.setdefault("secrets", {})[secret_name] = secret_obj
    path.write_text(json.dumps(data, indent=2))
    print(json.dumps(secret_obj, indent=2))
elif action == "show":
    secret_obj = vault.get("secrets", {}).get(secret_name)
    if not secret_obj:
        print(f"ERROR: (SecretNotFound) Secret '{secret_name}' not found in '{vault_name}'.", file=sys.stderr)
        sys.exit(3)
    print(json.dumps(secret_obj, indent=2))
else:
    print(f"Unsupported keyvault secret action: {action}", file=sys.stderr)
    sys.exit(1)
PY
    ;;

  "consumption budget")
    action="${1:-list}"
    shift || true
    env_name="dev"
    while [[ $# -gt 0 ]]; do
      case "$1" in
        --resource-group|-g)
          if [[ "$2" == *prod* ]]; then env_name="prod"; else env_name="dev"; fi
          shift 2
          ;;
        *) shift ;;
      esac
    done
    if [[ "${env_name}" == "prod" ]]; then
      amount=500
      spend=415.0
      rg="rg-inno-prod"
    else
      amount=50
      spend=26.5
      rg="rg-inno-dev"
    fi
    cat <<EOF
{
  "mode": "MOCK",
  "action": "${action}",
  "id": "/subscriptions/${SUBSCRIPTION_ID}/resourceGroups/${rg}/providers/Microsoft.Consumption/budgets/budget-inno-${env_name}",
  "name": "budget-inno-${env_name}",
  "amount": ${amount},
  "timeGrain": "Monthly",
  "currentSpend": {
    "amount": ${spend},
    "unit": "USD"
  },
  "notifications": {
    "Actual_GreaterThan_50_Percent": { "threshold": 50, "operator": "GreaterThan" },
    "Actual_GreaterThan_80_Percent": { "threshold": 80, "operator": "GreaterThan" },
    "Forecasted_GreaterThan_100_Percent": { "threshold": 100, "operator": "GreaterThan" }
  }
}
EOF
    ;;

  *)
    echo "Unsupported mock command: ${cmd} ${subcmd}" >&2
    exit 1
    ;;
esac
