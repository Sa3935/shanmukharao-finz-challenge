"""Split the challenge workbook's Raw Bank Transactions tab back into the nine
original source CSV files (named in the Source File column), so the demo can
show realistic multi-file uploads with overlapping ranges and duplicates.

Usage: python scripts/export_dataset_csvs.py <dataset.xlsx> <output_dir>
"""
import sys
from pathlib import Path
import pandas as pd

src, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
df = pd.read_excel(src, "Raw Bank Transactions", skiprows=3)
df["Transaction Date"] = pd.to_datetime(df["Transaction Date"]).dt.strftime("%Y-%m-%d")
df["Posted Date"] = pd.to_datetime(df["Posted Date"]).dt.strftime("%Y-%m-%d")
for name, grp in df.groupby("Source File"):
    grp.drop(columns=["Source File"]).to_csv(out / name, index=False)
    print(f"{name}: {len(grp)} rows")
