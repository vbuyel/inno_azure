"""Generate synthetic order datasets in CSV and Parquet formats."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random

import pandas as pd

CATEGORIES = ("electronics", "clothing", "home", "books", "sports")
STATUSES = ("completed", "pending", "cancelled", "refunded")
REGIONS = ("eu-west", "eu-north", "us-east", "ap-south")


def generate_orders_dataframe(num_rows: int = 100, seed: int = 42) -> pd.DataFrame:
    """Create a deterministic synthetic orders DataFrame."""
    if num_rows <= 0:
        raise ValueError("num_rows must be positive")

    rng = random.Random(seed)
    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

    records: list[dict[str, object]] = []
    for idx in range(1, num_rows + 1):
        created_at = base_ts + timedelta(minutes=rng.randint(0, 60 * 24 * 30))
        records.append(
            {
                "order_id": f"ORD-{idx:06d}",
                "customer_id": f"CUST-{rng.randint(1000, 9999)}",
                "product_category": rng.choice(CATEGORIES),
                "amount_usd": round(rng.uniform(5.0, 500.0), 2),
                "currency": "USD",
                "status": rng.choice(STATUSES),
                "region": rng.choice(REGIONS),
                "created_at": created_at.isoformat(),
            }
        )

    return pd.DataFrame.from_records(records)


def export_sample_data(
    output_dir: Path,
    num_rows: int = 100,
    seed: int = 42,
) -> dict[str, Path]:
    """Generate and write orders.csv and orders.parquet to output_dir."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    df = generate_orders_dataframe(num_rows=num_rows, seed=seed)

    csv_path = output_dir / "orders.csv"
    parquet_path = output_dir / "orders.parquet"

    df.to_csv(csv_path, index=False)
    df.to_parquet(parquet_path, index=False, engine="pyarrow")

    return {"csv": csv_path, "parquet": parquet_path}


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic CSV and Parquet data.")
    parser.add_argument("--rows", type=int, default=100, help="Number of rows to generate")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/generated"),
        help="Directory for generated files",
    )
    args = parser.parse_args()

    paths = export_sample_data(args.output_dir, num_rows=args.rows, seed=args.seed)
    print(f"Generated CSV:     {paths['csv']}")
    print(f"Generated Parquet: {paths['parquet']}")


if __name__ == "__main__":
    main()
