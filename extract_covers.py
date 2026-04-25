#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CESifo PDF cover extractor.
Renders the first page of each working paper PDF to PNG in the covers/ directory.
Usage: python extract_covers.py [--dpi 150] [--force]
Requires: pip install pymupdf
"""

import sys
import argparse
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

import fitz  # PyMuPDF

PDF_DIR   = Path("pdfs")
COVER_DIR = Path("covers")


def extract_cover(pdf_path: Path, out_path: Path, dpi: int = 150) -> bool:
    try:
        doc  = fitz.open(str(pdf_path))
        page = doc[0]
        mat  = fitz.Matrix(dpi / 72, dpi / 72)
        pix  = page.get_pixmap(matrix=mat, alpha=False)
        pix.save(str(out_path))
        doc.close()
        return True
    except Exception as e:
        print(f"  Error: {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Extract PDF cover pages as PNG")
    parser.add_argument("--dpi",   type=int, default=150, help="Render DPI (default: 150)")
    parser.add_argument("--force", action="store_true",   help="Re-extract even if PNG exists")
    args = parser.parse_args()

    COVER_DIR.mkdir(parents=True, exist_ok=True)

    pdfs    = sorted(PDF_DIR.glob("cesifo_wp*.pdf"))
    total   = len(pdfs)
    success = skipped = failed = 0

    print(f"Found {total} PDFs, extracting covers (DPI={args.dpi})...")

    for i, pdf_path in enumerate(pdfs, 1):
        out_path = COVER_DIR / f"{pdf_path.stem}.png"

        if out_path.exists() and not args.force:
            skipped += 1
            if i % 100 == 0:
                print(f"  [{i}/{total}] progress: success={success} skipped={skipped} failed={failed}")
            continue

        print(f"[{i}/{total}] {pdf_path.stem}", end=" ", flush=True)
        if extract_cover(pdf_path, out_path, dpi=args.dpi):
            print(f"OK ({out_path.stat().st_size // 1024} KB)")
            success += 1
        else:
            print("FAILED")
            failed += 1

        if i % 50 == 0:
            print(f"  --- [{i}/{total}] success={success} skipped={skipped} failed={failed} ---")

    print(f"\nDone! success={success} skipped={skipped} failed={failed} / total={total}")


if __name__ == "__main__":
    main()
