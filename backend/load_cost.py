"""
load_cost.py  (Milestone 4 - Step 1)
Reads the CSV files from ../data/m4/ and saves them into PostgreSQL.
"""
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(Path(__file__).resolve().parent / ".env")
DATA = Path(__file__).resolve().parent.parent / "data" / "m4"

DATE_COLS = {
    "cost_reports": ["report_date"],
    "budgets": ["budget_month"],
    "vendor_invoices": ["invoice_date", "invoice_month"],
    "cost_scenarios": ["period_start"],
}
TABLES = ["cost_reports", "budgets", "vendor_contracts", "vendor_invoices", "cost_scenarios"]


def main():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL not found. Check backend/.env")
    engine = create_engine(url)
    for name in TABLES:
        f = DATA / f"{name}.csv"
        if not f.exists():
            raise SystemExit(f"Missing {f}. Run generate_cost.py first.")
        df = pd.read_csv(f)
        for c in DATE_COLS.get(name, []):
            df[c] = pd.to_datetime(df[c])          # needed, otherwise dates load as text
        df.to_sql(name, engine, if_exists="replace", index=False, chunksize=5000)
        print(f"loaded {name:18s} {len(df):>6,} rows")

    with engine.connect() as conn:
        print("\nCheck from the database:")
        for name in TABLES:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {name}")).scalar()
            print(f"  {name:18s} {n:>6,}")


if __name__ == "__main__":
    main()