"""End-to-end demo: generate CSV/Parquet, upload to Azurite/Azure, read via SDK."""

from __future__ import annotations

from pathlib import Path

from ingestion.files.generate_data import export_sample_data
from ingestion.files.storage_client import (
    MEDALLION_CONTAINERS,
    ensure_containers,
    get_blob_service_client,
    list_blobs,
    read_csv_blob,
    read_parquet_blob,
    upload_file,
    upload_parquet_dataframe,
)


def run_demo(output_dir: Path = Path("data/generated"), num_rows: int = 50) -> None:
    service_client = get_blob_service_client()
    containers = ensure_containers(service_client, MEDALLION_CONTAINERS)
    print(f"Ensured containers: {containers}")

    files = export_sample_data(output_dir=output_dir, num_rows=num_rows)
    csv_info = upload_file(service_client, "raw", "orders/orders.csv", files["csv"])
    parquet_info = upload_file(service_client, "raw", "orders/orders.parquet", files["parquet"])
    print(f"Uploaded CSV:     {csv_info}")
    print(f"Uploaded Parquet: {parquet_info}")

    df_csv = read_csv_blob(service_client, "raw", "orders/orders.csv")
    df_parquet = read_parquet_blob(service_client, "raw", "orders/orders.parquet")
    print(f"Read CSV rows={len(df_csv)}, Parquet rows={len(df_parquet)}")

    # Promote completed orders to bronze and aggregated summary to silver
    df_completed = df_parquet[df_parquet["status"] == "completed"].copy()
    bronze_info = upload_parquet_dataframe(
        service_client, "bronze", "orders/completed_orders.parquet", df_completed
    )
    print(f"Promoted to bronze: {bronze_info}")
    print(f"Blobs in raw:    {list_blobs(service_client, 'raw')}")
    print(f"Blobs in bronze: {list_blobs(service_client, 'bronze')}")


if __name__ == "__main__":
    run_demo()
