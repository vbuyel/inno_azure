"""Azure Blob Storage & ADLS Gen2 SDK helpers (supports Azurite and Azure)."""

from __future__ import annotations

import io
import os
from pathlib import Path

from azure.core.exceptions import ResourceExistsError
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient
import pandas as pd

# Well-known Azurite local development connection string
DEFAULT_AZURITE_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;"
    "AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
)

MEDALLION_CONTAINERS: tuple[str, ...] = ("raw", "bronze", "silver", "gold")


def get_blob_service_client(
    connection_string: str | None = None,
    account_url: str | None = None,
) -> BlobServiceClient:
    """Build a BlobServiceClient from connection string, env var, or DefaultAzureCredential."""
    conn_str = connection_string or os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if conn_str:
        return BlobServiceClient.from_connection_string(conn_str)

    url = account_url or os.getenv("AZURE_STORAGE_ACCOUNT_URL")
    if url:
        return BlobServiceClient(account_url=url, credential=DefaultAzureCredential())

    return BlobServiceClient.from_connection_string(DEFAULT_AZURITE_CONNECTION_STRING)


def ensure_containers(
    service_client: BlobServiceClient,
    containers: tuple[str, ...] = MEDALLION_CONTAINERS,
) -> list[str]:
    """Create containers if they do not already exist."""
    created_or_existing: list[str] = []
    for name in containers:
        try:
            service_client.create_container(name)
        except ResourceExistsError:
            pass
        created_or_existing.append(name)
    return created_or_existing


def upload_file(
    service_client: BlobServiceClient,
    container_name: str,
    blob_name: str,
    file_path: Path,
    overwrite: bool = True,
) -> dict[str, object]:
    """Upload a local file (CSV, Parquet, etc.) to Blob Storage."""
    file_path = Path(file_path)
    blob_client = service_client.get_blob_client(container=container_name, blob=blob_name)
    with file_path.open("rb") as data:
        result = blob_client.upload_blob(data, overwrite=overwrite)
    return {
        "container": container_name,
        "blob": blob_name,
        "size_bytes": file_path.stat().st_size,
        "etag": result.get("etag"),
    }


def upload_parquet_dataframe(
    service_client: BlobServiceClient,
    container_name: str,
    blob_name: str,
    df: pd.DataFrame,
    overwrite: bool = True,
) -> dict[str, object]:
    """Serialize a DataFrame to Parquet in memory and upload it to Blob Storage."""
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, engine="pyarrow")
    payload = buf.getvalue()
    blob_client = service_client.get_blob_client(container=container_name, blob=blob_name)
    result = blob_client.upload_blob(payload, overwrite=overwrite)
    return {
        "container": container_name,
        "blob": blob_name,
        "size_bytes": len(payload),
        "etag": result.get("etag"),
    }


def list_blobs(
    service_client: BlobServiceClient,
    container_name: str,
    prefix: str | None = None,
) -> list[str]:
    """List blob names inside a container."""
    container_client = service_client.get_container_client(container_name)
    return [blob.name for blob in container_client.list_blobs(name_starts_with=prefix)]


def read_blob_bytes(
    service_client: BlobServiceClient,
    container_name: str,
    blob_name: str,
) -> bytes:
    """Download raw bytes of a blob via Azure Storage Python SDK."""
    blob_client = service_client.get_blob_client(container=container_name, blob=blob_name)
    return blob_client.download_blob().readall()


def read_csv_blob(
    service_client: BlobServiceClient,
    container_name: str,
    blob_name: str,
) -> pd.DataFrame:
    """Download a CSV blob and parse it into a pandas DataFrame."""
    raw = read_blob_bytes(service_client, container_name, blob_name)
    return pd.read_csv(io.BytesIO(raw))


def read_parquet_blob(
    service_client: BlobServiceClient,
    container_name: str,
    blob_name: str,
) -> pd.DataFrame:
    """Download a Parquet blob and parse it into a pandas DataFrame."""
    raw = read_blob_bytes(service_client, container_name, blob_name)
    return pd.read_parquet(io.BytesIO(raw), engine="pyarrow")
