#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Download loop: auto-restarts download_pdfs.py until all papers are done.
Usage: python run_loop.py
"""
import sys
import csv
import time
import subprocess
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

PYTHON   = sys.executable
SCRIPT   = Path(__file__).parent / "download_pdfs.py"
CSV_PATH = Path("cesifo_papers.csv")


def count_pending() -> int:
    if not CSV_PATH.exists():
        return 0
    with open(CSV_PATH, "r", encoding="utf-8", newline="") as f:
        return sum(1 for r in csv.DictReader(f) if r.get("pdf_downloaded") in ("no", "failed", ""))


def main():
    round_num = 0
    while True:
        pending = count_pending()
        if pending == 0:
            print("All papers downloaded!")
            break

        round_num += 1
        print(f"\n{'='*60}")
        print(f"Round {round_num} — {pending} papers remaining")
        print(f"{'='*60}")

        result = subprocess.run([PYTHON, str(SCRIPT)])

        if result.returncode != 0:
            print(f"Script exited with code {result.returncode}, retrying in 10s...")
            time.sleep(10)
            continue

        if count_pending() == 0:
            print("\nAll papers downloaded!")
            break

        print(f"\n{count_pending()} still pending, waiting 60s before next round...")
        time.sleep(60)


if __name__ == "__main__":
    main()
