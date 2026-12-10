"""Integration and unit tests for Azure Storage SDK, data generator, RBAC/ACL, and Azurite."""

from __future__ import annotations

from pathlib import Path
import socket
import subprocess
import time

from azure.core.exceptions import HttpResponseError
from azure.storage.blob import BlobServiceClient, ContainerSasPermissions
import pandas as pd
import pytest

from ingestion.files.access_control import (
    build_container_client_with_sas,
    evaluate_rbac_and_acl,
    probe_container_access,
)
from ingestion.files.generate_data import export_sample_data, generate_orders_dataframe
from ingestion.files.storage_client import (
    DEFAULT_AZURITE_CONNECTION_STRING,
    MEDALLION_CONTAINERS,
    ensure_containers,
    list_blobs,
    read_csv_blob,
    read_parquet_blob,
    upload_file,
    upload_parquet_dataframe,
)


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


@pytest.fixture(scope="session")
def azurite_service(tmp_path_factory: pytest.TempPathFactory) -> BlobServiceClient:
    """Start a local Azurite blob service for the test session if not already running."""
    proc: subprocess.Popen[str] | None = None
    if not _is_port_open("127.0.0.1", 10000):
        azurite_dir = tmp_path_factory.mktemp("azurite_data")
        proc = subprocess.Popen(
            [
                "azurite-blob",
                "--silent",
                "--location",
                str(azurite_dir),
                "--blobHost",
                "127.0.0.1",
                "--blobPort",
                "10000",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        for _ in range(30):
            if _is_port_open("127.0.0.1", 10000):
                break
            time.sleep(0.2)
        else:
            proc.terminate()
            pytest.fail("Azurite failed to start on 127.0.0.1:10000")

    client = BlobServiceClient.from_connection_string(DEFAULT_AZURITE_CONNECTION_STRING)
    ensure_containers(client, MEDALLION_CONTAINERS)
    yield client

    if proc is not None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_generate_sample_data(tmp_path: Path) -> None:
    paths = export_sample_data(tmp_path, num_rows=25, seed=7)
    assert paths["csv"].exists()
    assert paths["parquet"].exists()

    df_csv = pd.read_csv(paths["csv"])
    df_parquet = pd.read_parquet(paths["parquet"], engine="pyarrow")
    assert len(df_csv) == 25
    assert len(df_parquet) == 25
    assert list(df_csv.columns) == list(df_parquet.columns)
    assert df_csv["order_id"].iloc[0] == "ORD-000001"


def test_azurite_containers_created(azurite_service: BlobServiceClient) -> None:
    existing = {c.name for c in azurite_service.list_containers()}
    assert set(MEDALLION_CONTAINERS).issubset(existing)


def test_upload_and_read_csv_and_parquet_via_sdk(
    azurite_service: BlobServiceClient,
    tmp_path: Path,
) -> None:
    paths = export_sample_data(tmp_path, num_rows=30, seed=99)

    csv_upload = upload_file(azurite_service, "raw", "test_orders/orders.csv", paths["csv"])
    pq_upload = upload_file(azurite_service, "raw", "test_orders/orders.parquet", paths["parquet"])

    assert csv_upload["size_bytes"] > 0
    assert pq_upload["size_bytes"] > 0

    blobs = list_blobs(azurite_service, "raw", prefix="test_orders/")
    assert "test_orders/orders.csv" in blobs
    assert "test_orders/orders.parquet" in blobs

    df_csv = read_csv_blob(azurite_service, "raw", "test_orders/orders.csv")
    df_pq = read_parquet_blob(azurite_service, "raw", "test_orders/orders.parquet")

    assert len(df_csv) == 30
    assert len(df_pq) == 30
    assert set(df_pq["status"].unique()).issubset({"completed", "pending", "cancelled", "refunded"})

    # Promote filtered records to bronze
    df_bronze = df_pq[df_pq["amount_usd"] >= 100.0].copy()
    upload_parquet_dataframe(azurite_service, "bronze", "test_orders/high_value.parquet", df_bronze)
    df_bronze_read = read_parquet_blob(azurite_service, "bronze", "test_orders/high_value.parquet")
    assert len(df_bronze_read) == len(df_bronze)


def test_identity_access_levels_on_azurite(azurite_service: BlobServiceClient) -> None:
    # Seed a file in gold for reader identity to read
    df_gold = generate_orders_dataframe(num_rows=5, seed=1)
    upload_parquet_dataframe(azurite_service, "gold", "summary/gold_sample.parquet", df_gold)

    # 1. Contributor identity on bronze: read + write + delete allowed
    contributor_client = build_container_client_with_sas(
        "bronze",
        ContainerSasPermissions(read=True, write=True, create=True, delete=True, list=True),
    )
    contrib_results = probe_container_access(
        "pipeline_contributor", contributor_client, "bronze", "probe.txt"
    )
    assert all(r.allowed for r in contrib_results), contrib_results

    # 2. Analyst reader identity on gold: read/list allowed, write & delete denied (HTTP 403)
    reader_client = build_container_client_with_sas(
        "gold",
        ContainerSasPermissions(read=True, list=True),
    )
    reader_results = {
        r.action: r
        for r in probe_container_access("analyst_reader", reader_client, "gold", "probe.txt")
    }
    assert reader_results["read_list"].allowed is True
    assert reader_results["write"].allowed is False
    assert reader_results["write"].status_code == 403
    assert reader_results["delete"].allowed is False
    assert reader_results["delete"].status_code == 403

    # 3. Analyst reader identity has no SAS for raw -> accessing raw with gold SAS fails (403)
    raw_via_gold_sas = reader_client.url.replace("/gold?", "/raw?")
    from azure.storage.blob import ContainerClient

    unauthorized_raw_client = ContainerClient.from_container_url(raw_via_gold_sas)
    with pytest.raises(HttpResponseError) as exc_info:
        list(unauthorized_raw_client.list_blobs())
    assert exc_info.value.status_code == 403


def test_rbac_and_acl_policy_model() -> None:
    rbac_assignments = {
        "pipeline_contributor": {
            "principal_id": "11111111-1111-1111-1111-111111111111",
            "role_definition_name": "Storage Blob Data Contributor",
            "scope": "/subscriptions/000/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/st",
        },
        "analyst_reader": {
            "principal_id": "22222222-2222-2222-2222-222222222222",
            "role_definition_name": "Storage Blob Data Reader",
            "scope": "/subscriptions/000/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/st/blobServices/default/containers/gold",
        },
    }
    container_acls = {
        "raw": {"44444444-4444-4444-4444-444444444444": "rw-", "other": "---"},
        "gold": {"other": "---"},
    }

    # Contributor can read/write/delete everywhere
    assert evaluate_rbac_and_acl(
        "11111111-1111-1111-1111-111111111111", "raw", "write", rbac_assignments, container_acls
    )
    assert evaluate_rbac_and_acl(
        "11111111-1111-1111-1111-111111111111", "gold", "read", rbac_assignments, container_acls
    )

    # Analyst can only read gold
    assert evaluate_rbac_and_acl(
        "22222222-2222-2222-2222-222222222222", "gold", "read", rbac_assignments, container_acls
    )
    assert not evaluate_rbac_and_acl(
        "22222222-2222-2222-2222-222222222222", "gold", "write", rbac_assignments, container_acls
    )
    assert not evaluate_rbac_and_acl(
        "22222222-2222-2222-2222-222222222222", "raw", "read", rbac_assignments, container_acls
    )

    # ACL-only ingestor can write to raw, but not read gold
    assert evaluate_rbac_and_acl(
        "44444444-4444-4444-4444-444444444444", "raw", "write", rbac_assignments, container_acls
    )
    assert not evaluate_rbac_and_acl(
        "44444444-4444-4444-4444-444444444444", "gold", "read", rbac_assignments, container_acls
    )
