#!/usr/bin/env bash
# One-command setup: venv, dependencies, demo data. Safe to re-run.
set -e
cd "$(dirname "$0")"

PY=python3; command -v python3 >/dev/null || PY=python
echo "==> Creating virtualenv"
$PY -m venv .venv
source .venv/bin/activate 2>/dev/null || source .venv/Scripts/activate

echo "==> Installing dependencies"
python -m pip install -q --upgrade pip
pip install -q -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "==> Created .env from template — open it in your editor and fill in:"
  echo "    GEMINI_API_KEY, QBO_CLIENT_ID, QBO_CLIENT_SECRET"
fi

XLSX=$(ls *.xlsx 2>/dev/null | head -1)
if [ -n "$XLSX" ]; then
  echo "==> Exporting demo CSVs from $XLSX"
  python scripts/export_dataset_csvs.py "$XLSX" data/
else
  echo "!! Place Finz_Accounting_Data_Engineering_Challenge_Dataset.xlsx in this folder,"
  echo "   then run: python scripts/export_dataset_csvs.py <file.xlsx> data/"
fi

echo "==> Done. Make sure MongoDB is running, then start the app with: ./run.sh"
