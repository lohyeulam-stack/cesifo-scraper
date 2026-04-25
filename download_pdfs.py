#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CESifo PDF downloader using undetected-chromedriver.

Fastly CDN bypass strategy:
  - Launch real Chrome (non-headless) via undetected-chromedriver to establish a session
  - Visit the ifo.de homepage to pass the JS Challenge (~8 s)
  - Use fetch() inside the browser context to download each PDF, inheriting session cookies

Proxy / CDP 502 fix:
  - System proxy env vars route ChromeDriver↔Chrome CDP traffic through the proxy → 502
  - os.environ excludes localhost before importing undetected_chromedriver
"""

import sys
import csv
import time
import base64
from pathlib import Path

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

import os
# Must be set before importing undetected_chromedriver — otherwise CDP traffic routes through proxy and returns 502
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

import undetected_chromedriver as uc

# ============ Config (edit as needed) ============
CSV_PATH      = Path("cesifo_papers.csv")
PDF_DIR       = Path("pdfs")
CHROMEDRIVER  = Path(r"C:\Users\YOUR_USER\chromedriver147\chromedriver.exe")  # path to your chromedriver binary
CHROME_VER    = 147          # your Chrome major version number
PROXY         = "http://127.0.0.1:7890"   # set "" for no proxy
MIN_PDF_BYTES = 10_000
DELAY         = 2.0          # seconds between downloads
# ==================================================

PDF_DIR.mkdir(parents=True, exist_ok=True)

CSV_FIELDS = [
    "paper_no", "title", "authors", "year", "date", "jel_codes",
    "url_alias", "detail_url", "pdf_url", "node_id", "uuid",
    "fetched_at", "pdf_downloaded",
]


def load_csv() -> list[dict]:
    with open(CSV_PATH, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_csv(rows: list[dict]) -> None:
    with open(CSV_PATH, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(rows)


def make_driver() -> uc.Chrome:
    options = uc.ChromeOptions()
    if PROXY:
        options.add_argument(f"--proxy-server={PROXY}")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    # Don't set headless — Fastly detects headless fingerprints
    return uc.Chrome(
        options=options,
        driver_executable_path=str(CHROMEDRIVER),
        use_subprocess=True,
        version_main=CHROME_VER,
    )


def download_via_fetch(driver: uc.Chrome, pdf_url: str, dest: Path) -> bool:
    """
    Download a PDF via fetch() inside an established browser session.
    fetch() inherits cookies and session state, bypassing Fastly's bot detection.
    """
    try:
        result = driver.execute_async_script(
            """
            const [url, callback] = arguments;
            fetch(url, {
                credentials: 'include',
                headers: {
                    'Accept': 'application/pdf,*/*',
                    'Referer': 'https://www.ifo.de/en/cesifo/publications/cesifo-working-papers'
                }
            }).then(r => r.ok ? r.arrayBuffer() : null)
              .then(buf => {
                  if (!buf) { callback(null); return; }
                  const bytes = new Uint8Array(buf);
                  let bin = '';
                  for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
                  callback(btoa(bin));
              })
              .catch(() => callback(null));
            """,
            pdf_url,
        )
        if not result:
            return False
        data = base64.b64decode(result)
        if data[:4] == b"%PDF" and len(data) >= MIN_PDF_BYTES:
            dest.write_bytes(data)
            return True
        print(f"    Non-PDF response ({len(data)} bytes)", end=" ")
        return False
    except Exception as e:
        print(f"    fetch error: {e}", end=" ")
        return False


def main():
    print("=" * 60)
    print("CESifo PDF Downloader (undetected-chromedriver)")
    print("=" * 60)

    rows = load_csv()
    pending = [r for r in rows if r.get("pdf_downloaded") in ("no", "failed", "")]
    print(f"Pending: {len(pending)} | Done: {len(rows) - len(pending)} | Total: {len(rows)}")

    if not pending:
        print("Nothing to download, exiting")
        return

    row_map = {r["paper_no"]: r for r in rows}
    success = fail = 0

    print("Launching Chrome...")
    driver = make_driver()
    driver.set_page_load_timeout(90)

    try:
        print("Visiting homepage to establish session (waiting for JS Challenge, ~8 s)...")
        driver.get("https://www.ifo.de/en/cesifo/publications/cesifo-working-papers")
        time.sleep(8)
        print(f"  Page title: {driver.title[:60]}")

        for i, paper in enumerate(pending, 1):
            no      = paper["paper_no"]
            pdf_url = paper.get("pdf_url", "")
            dest    = PDF_DIR / f"cesifo_wp{no}.pdf"

            if not pdf_url:
                print(f"[{i}/{len(pending)}] No.{no} no URL, skipping")
                row_map[no]["pdf_downloaded"] = "failed"
                fail += 1
                continue

            if dest.exists() and dest.stat().st_size > MIN_PDF_BYTES and dest.read_bytes()[:4] == b"%PDF":
                row_map[no]["pdf_downloaded"] = "yes"
                success += 1
                print(f"[{i}/{len(pending)}] No.{no} already exists, skipping")
                continue

            print(f"[{i}/{len(pending)}] No.{no} {paper.get('title','')[:40]}...", end=" ", flush=True)

            ok = download_via_fetch(driver, pdf_url, dest)
            if ok:
                print(f"OK ({dest.stat().st_size // 1024} KB)")
                row_map[no]["pdf_downloaded"] = "yes"
                success += 1
            else:
                print("FAILED")
                row_map[no]["pdf_downloaded"] = "failed"
                fail += 1

            time.sleep(DELAY)

            if i % 50 == 0:
                save_csv(list(row_map.values()))
                print(f"  [progress] {i}/{len(pending)} | success: {success} failed: {fail}")

    finally:
        driver.quit()
        save_csv(list(row_map.values()))

    print(f"\nSuccess: {success} | Failed: {fail}")
    print("Done!")


if __name__ == "__main__":
    main()
