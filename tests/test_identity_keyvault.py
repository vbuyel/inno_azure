"""Tests for Managed Identity, DefaultAzureCredential, Key Vault secrets, and 403 diagnosis."""

from __future__ import annotations

from pathlib import Path

from azure.core.exceptions import HttpResponseError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient, ContainerClient, ContainerSasPermissions
import pytest

from ingestion.files.access_control import build_container_client_with_sas
from ingestion.files.adls_keyvault_auth_demo import (
    AUTHORIZED_PRINCIPAL_ID,
    UNAUTHORIZED_PRINCIPAL_ID,
    run_demo,
    verify_cli_auth,
)
from ingestion.files.keyvault_client import (
    MockSecretClient,
    build_default_credential,
    diagnose_403_error,
    get_secret_client,
)
from tests.test_storage_azurite import azurite_service  # noqa: F401


def test_default_azure_credential_and_mock_cli_auth() -> None:
    cred = build_default_credential()
    assert isinstance(cred, DefaultAzureCredential)

    auth = verify_cli_auth(use_mock=True)
    assert auth["mode"] == "MOCK"
    assert auth["subscription_id"] == "00000000-0000-0000-0000-000000000000"
    assert auth["token_type"] == "Bearer"


def test_key_vault_secret_set_get_and_403_investigation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kv_state = tmp_path / "mock-kv.json"
    monkeypatch.setenv("MOCK_AZ_KV_STATE_FILE", str(kv_state))

    officer = MockSecretClient(
        vault_name="kv-inno-mock",
        principal_id="00000000-0000-0000-0000-000000000099",
        rbac_assignments={"00000000-0000-0000-0000-000000000099": "Key Vault Secrets Officer"},
    )
    created = officer.set_secret("test-secret", "super-secret-42")
    assert created.name == "test-secret"
    assert created.value == "super-secret-42"

    authorized_reader = get_secret_client(principal_id=AUTHORIZED_PRINCIPAL_ID)
    fetched = authorized_reader.get_secret("test-secret")
    assert fetched.value == "super-secret-42"

    # Identity without Key Vault RBAC role gets HTTP 403
    unauthorized_reader = get_secret_client(principal_id=UNAUTHORIZED_PRINCIPAL_ID)
    with pytest.raises(HttpResponseError) as exc_info:
        unauthorized_reader.get_secret("test-secret")

    assert exc_info.value.status_code == 403
    diag = diagnose_403_error(
        exc_info.value,
        resource_type="key_vault",
        principal_id=UNAUTHORIZED_PRINCIPAL_ID,
    )
    assert diag.status_code == 403
    assert diag.error_code == "Forbidden"
    assert "Key Vault Secrets User" in diag.remediation


def test_storage_403_with_unauthorized_identity_on_azurite(
    azurite_service: BlobServiceClient,  # noqa: F811
) -> None:
    gold_sas = build_container_client_with_sas(
        "gold", ContainerSasPermissions(read=True, list=True)
    )
    unauthorized_raw = ContainerClient.from_container_url(gold_sas.url.replace("/gold?", "/raw?"))

    with pytest.raises(HttpResponseError) as exc_info:
        unauthorized_raw.upload_blob(name="denied.txt", data=b"nope", overwrite=True)

    assert exc_info.value.status_code == 403
    diag = diagnose_403_error(
        exc_info.value,
        resource_type="storage",
        principal_id=UNAUTHORIZED_PRINCIPAL_ID,
    )
    assert diag.status_code == 403
    assert "Storage Blob Data Contributor" in diag.remediation


def test_adls_keyvault_auth_demo_end_to_end(
    azurite_service: BlobServiceClient,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MOCK_AZ_KV_STATE_FILE", str(tmp_path / "demo-kv.json"))
    run_demo()
