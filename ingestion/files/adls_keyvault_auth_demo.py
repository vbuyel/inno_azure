"""End-to-end demo: DefaultAzureCredential, Azure CLI auth, ADLS R/W, Key Vault secrets, and 403 investigation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from azure.core.exceptions import HttpResponseError
from azure.storage.blob import ContainerSasPermissions

from ingestion.files.access_control import build_container_client_with_sas
from ingestion.files.keyvault_client import (
    MockSecretClient,
    build_default_credential,
    diagnose_403_error,
    get_secret_client,
)
from ingestion.files.storage_client import (
    MEDALLION_CONTAINERS,
    ensure_containers,
    get_blob_service_client,
    read_blob_bytes,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MOCK_AZ_SCRIPT = PROJECT_ROOT / "scripts" / "mock-az.sh"

AUTHORIZED_PRINCIPAL_ID = "11111111-1111-1111-1111-111111111111"
UNAUTHORIZED_PRINCIPAL_ID = "99999999-9999-9999-9999-999999999999"


def verify_cli_auth(use_mock: bool = True) -> dict[str, str]:
    """Verify Azure CLI login (via real `az` or `scripts/mock-az.sh` in mock mode)."""
    cmd = (
        [str(MOCK_AZ_SCRIPT), "account", "show"]
        if use_mock
        else ["az", "account", "show", "-o", "json"]
    )
    proc = subprocess.run(cmd, check=True, capture_output=True, text=True)
    account = json.loads(proc.stdout)

    token_cmd = (
        [
            str(MOCK_AZ_SCRIPT),
            "account",
            "get-access-token",
            "--resource",
            "https://vault.azure.net",
        ]
        if use_mock
        else [
            "az",
            "account",
            "get-access-token",
            "--resource",
            "https://vault.azure.net",
            "-o",
            "json",
        ]
    )
    token_proc = subprocess.run(token_cmd, check=True, capture_output=True, text=True)
    token_info = json.loads(token_proc.stdout)
    return {
        "mode": "MOCK" if use_mock else "AZURE",
        "subscription_id": account["id"],
        "user": account["user"]["name"],
        "token_type": token_info["tokenType"],
    }


def run_demo() -> None:
    use_mock = not bool(os.getenv("AZURE_STORAGE_ACCOUNT_URL") and os.getenv("AZURE_KEY_VAULT_URL"))
    mode_label = "[MOCK MODE]" if use_mock else "[AZURE LIVE MODE]"
    print(f"=== {mode_label} Managed Identity, ADLS & Key Vault Demo ===")

    # 1. DefaultAzureCredential + Azure CLI auth check
    credential = build_default_credential(managed_identity_client_id=os.getenv("AZURE_CLIENT_ID"))
    print(f"Initialized DefaultAzureCredential: {type(credential).__name__}")
    auth_info = verify_cli_auth(use_mock=use_mock)
    print(
        f"CLI Auth verified ({auth_info['mode']}): user={auth_info['user']}, sub={auth_info['subscription_id']}"
    )

    # 2. ADLS / Blob Storage read & write
    service_client = get_blob_service_client()
    ensure_containers(service_client, MEDALLION_CONTAINERS)
    test_blob = "identity_check/adls_auth_test.txt"
    payload = b"ADLS Gen2 read/write check via DefaultAzureCredential"
    blob_client = service_client.get_blob_client(container="raw", blob=test_blob)
    blob_client.upload_blob(payload, overwrite=True)
    downloaded = read_blob_bytes(service_client, "raw", test_blob)
    assert downloaded == payload
    print(f"ADLS/Blob R/W OK: container=raw, blob={test_blob}, bytes={len(downloaded)}")

    # 3. Key Vault: store and retrieve test secret
    if use_mock:
        officer_kv = MockSecretClient(
            vault_name="kv-inno-mock",
            principal_id="00000000-0000-0000-0000-000000000099",
            rbac_assignments={"00000000-0000-0000-0000-000000000099": "Key Vault Secrets Officer"},
        )
        officer_kv.set_secret("test-secret", "inno-azure-mock-secret-value")
        reader_kv = get_secret_client(principal_id=AUTHORIZED_PRINCIPAL_ID)
    else:
        reader_kv = get_secret_client(credential=credential)
        reader_kv.set_secret("test-secret", "inno-azure-dev-secret-value")

    secret = reader_kv.get_secret("test-secret")
    print(f"Key Vault secret read OK: name={secret.name}, length={len(secret.value)}")

    # 4. Unauthorized identity -> 403 investigation (Key Vault + Storage)
    unauth_kv = get_secret_client(principal_id=UNAUTHORIZED_PRINCIPAL_ID)
    try:
        unauth_kv.get_secret("test-secret")
    except HttpResponseError as exc:
        diag = diagnose_403_error(
            exc, resource_type="key_vault", principal_id=UNAUTHORIZED_PRINCIPAL_ID
        )
        print(f"Key Vault 403 captured -> status={diag.status_code}, code={diag.error_code}")
        print(f"  Root cause:  {diag.root_cause}")
        print(f"  Remediation: {diag.remediation}")

    if use_mock:
        # Probe Azurite with a read-only SAS on 'gold' to trigger real HTTP 403 on write to 'raw'
        gold_sas_client = build_container_client_with_sas(
            "gold",
            ContainerSasPermissions(read=True, list=True),
        )
        from azure.storage.blob import ContainerClient

        raw_unauth_client = ContainerClient.from_container_url(
            gold_sas_client.url.replace("/gold?", "/raw?")
        )
        try:
            raw_unauth_client.upload_blob(name="unauth_probe.txt", data=b"denied", overwrite=True)
        except HttpResponseError as exc:
            diag = diagnose_403_error(
                exc, resource_type="storage", principal_id=UNAUTHORIZED_PRINCIPAL_ID
            )
            print(f"Storage 403 captured -> status={diag.status_code}, code={diag.error_code}")
            print(f"  Root cause:  {diag.root_cause}")
            print(f"  Remediation: {diag.remediation}")


if __name__ == "__main__":
    run_demo()
