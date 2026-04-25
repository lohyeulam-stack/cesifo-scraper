# CESifo Working Papers Scraper

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)]()

A complete pipeline to bulk-download all **~12,600 CESifo Working Papers** from [ifo.de](https://www.ifo.de/en/cesifo/publications/cesifo-working-papers) — including metadata, PDFs, and cover images. Bypasses Fastly CDN's JS Challenge using a real Chrome session via `undetected-chromedriver`.

---

## Table of Contents

- [Features](#features)
- [How It Works](#how-it-works)
  - [Metadata fetch](#1-metadata-fetch-fetch_paperspy)
  - [Fastly CDN bypass](#2-fastly-cdn-bypass-download_pdfspy)
  - [Auto-restart loop](#3-auto-restart-loop-run_looppy)
  - [Cover extraction](#4-cover-extraction-extract_coverspy)
- [Why not just `requests.get()`?](#why-not-just-requestsget)
- [Proxy & CDP 502 Fix](#proxy--cdp-502-fix)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [Output Structure](#output-structure)
- [CSV Schema](#csv-schema)
- [Technical Notes](#technical-notes)
- [License](#license)

---

## Features

| Feature | Details |
|---------|---------|
| **Full metadata** | Pulls all ~12,600 papers from ifo.de's internal Elasticsearch API — no scraping of HTML pages |
| **PDF download** | Bypasses Fastly CDN JS Challenge with no API key, no paid proxy |
| **Incremental** | All four scripts are safe to re-run at any time; completed items are skipped |
| **Crash recovery** | `run_loop.py` auto-restarts the downloader if Chrome crashes or the network drops |
| **Cover images** | Renders the first page of each PDF to PNG via PyMuPDF |
| **Pagination** | Handles ES `max_result_window=10000` limit by auto-switching to `search_after` |

---

## How It Works

### 1. Metadata fetch (`fetch_papers.py`)

ifo.de exposes an internal Elasticsearch endpoint used by its own search UI. The script queries it directly with a filter for the CESifo Working Papers series (`field_series.target_id: 34833`), collecting fields like title, authors, JEL codes, and the constructed PDF URL.

**Pagination strategy:**
- Phase 1: Standard `from`-based pagination up to offset 9,900 (ES hard limit)
- Phase 2: Automatic switch to `search_after` cursor pagination for the remaining records

**Incremental mode:** On re-runs, already-known `paper_no` values are loaded from the CSV and skipped. The script exits early if 300 consecutive papers are already present (meaning it has caught up with the known range).

### 2. Fastly CDN bypass (`download_pdfs.py`)

ifo.de protects its PDF files with **Fastly CDN JS Challenge**. A direct HTTP request returns a ~3 KB HTML challenge page instead of the PDF:

```
HTTP 200 OK
Content-Type: text/html
<html>...JS challenge page...</html>   ← not a PDF
```

**The bypass:**

1. Launch a real, visible Chrome window (non-headless) via `undetected-chromedriver`
2. Navigate to the ifo.de working papers page — Chrome executes the JS Challenge and establishes a valid session (~8 s)
3. Use `driver.execute_async_script` to run `fetch()` *inside* the browser context, inheriting the established session cookies
4. The browser returns an `ArrayBuffer`, base64-encoded back to Python

```python
result = driver.execute_async_script("""
    const [url, callback] = arguments;
    fetch(url, {
        credentials: 'include',
        headers: {
            'Accept': 'application/pdf,*/*',
            'Referer': 'https://www.ifo.de/en/cesifo/publications/cesifo-working-papers'
        }
    })
    .then(r => r.ok ? r.arrayBuffer() : null)
    .then(buf => {
        if (!buf) { callback(null); return; }
        const bytes = new Uint8Array(buf);
        let bin = '';
        for (let i = 0; i < bytes.byteLength; i++) bin += String.fromCharCode(bytes[i]);
        callback(btoa(bin));
    })
    .catch(() => callback(null));
""", pdf_url)

data = base64.b64decode(result)   # valid PDF bytes, starts with b"%PDF"
```

Each downloaded file is validated: must start with `%PDF` and be at least 10 KB. The CSV field `pdf_downloaded` is updated to `yes` / `failed` after each attempt, and checkpointed every 50 papers.

### 3. Auto-restart loop (`run_loop.py`)

Chrome occasionally crashes mid-run (OOM, network timeout, Fastly re-challenges). `run_loop.py` wraps `download_pdfs.py` in an infinite loop:

```
Round 1 — 12,604 papers remaining
...Chrome downloads until crash or completion...
Script exited with code 1, retrying in 10s...

Round 2 — 11,203 papers remaining
...
All papers downloaded!
```

It counts pending papers from the CSV before each round, so progress is never lost.

### 4. Cover extraction (`extract_covers.py`)

Uses [PyMuPDF](https://pymupdf.readthedocs.io/) to render the first page of each PDF to a PNG:

```python
doc  = fitz.open("cesifo_wp12622.pdf")
page = doc[0]
mat  = fitz.Matrix(dpi / 72, dpi / 72)   # e.g. 150 DPI → 2.083× scale
pix  = page.get_pixmap(matrix=mat, alpha=False)
pix.save("covers/cesifo_wp12622.png")
```

Supports `--dpi` (default 150) and `--force` (re-extract even if PNG exists).

---

## Why not just `requests.get()`?

```python
import requests
r = requests.get("https://www.ifo.de/DocDL/cesifo1_wp12622.pdf")
print(r.headers["Content-Type"])   # text/html  ← challenge page, not PDF
print(len(r.content))              # ~3200 bytes
```

Fastly's JS Challenge requires a browser capable of executing JavaScript to solve the challenge token before any content is served. Standard HTTP clients cannot pass this check. The browser-based `fetch()` approach reuses the already-validated session, so the CDN serves the real file.

---

## Proxy & CDP 502 Fix

If your system has an HTTP proxy configured (e.g. Clash on `http://127.0.0.1:7890`), ChromeDriver communicates with Chrome over DevTools Protocol on `http://localhost:<random-port>`. That localhost traffic gets routed through the proxy and returns **502**.

Fix — must be applied **before** `import undetected_chromedriver`:

```python
import os
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")

import undetected_chromedriver as uc   # now safe
```

---

## Prerequisites

- Python 3.11+
- Google Chrome (note your major version number, e.g. `147`)
- ChromeDriver matching your Chrome version — download from [chromedriver.chromium.org](https://chromedriver.chromium.org/) or [googlechromelabs.github.io/chrome-for-testing](https://googlechromelabs.github.io/chrome-for-testing/)

Check your Chrome version:

```
chrome://version/
```

---

## Installation

```bash
git clone https://github.com/lohyeulam-stack/cesifo-scraper.git
cd cesifo-scraper
pip install requests undetected-chromedriver pymupdf
```

---

## Configuration

### `download_pdfs.py`

```python
CSV_PATH      = Path("cesifo_papers.csv")
PDF_DIR       = Path("pdfs")
CHROMEDRIVER  = Path(r"C:\path\to\chromedriver.exe")   # ← edit this
CHROME_VER    = 147       # ← match your Chrome major version
PROXY         = "http://127.0.0.1:7890"   # set "" if you don't use a proxy
MIN_PDF_BYTES = 10_000    # files smaller than this are treated as failures
DELAY         = 2.0       # seconds between downloads (be respectful)
```

### `fetch_papers.py`

```python
CSV_PATH    = Path("cesifo_papers.csv")
PROXY       = ""          # proxy URL or "" for none
BATCH_SIZE  = 100         # ES page size (max 1000, 100 is more stable)
DELAY       = 0.5         # seconds between API requests
```

---

## Usage

```bash
# Step 1 — fetch metadata for all ~12,600 papers → cesifo_papers.csv
python fetch_papers.py

# Step 2 — download all PDFs (auto-restarts on crash until all done)
python run_loop.py

# Step 3 (optional) — extract first-page cover images → covers/*.png
python extract_covers.py --dpi 150
```

You can also run the downloader directly for a single session (without auto-restart):

```bash
python download_pdfs.py
```

**Expected runtime:** Fetching metadata takes a few minutes. Downloading ~12,600 PDFs at 2 s/paper takes roughly 7–8 hours over a single Chrome session.

---

## Output Structure

```
cesifo_papers.csv       # metadata + per-paper download status
pdfs/
  cesifo_wp12622.pdf
  cesifo_wp12621.pdf
  cesifo_wp12620.pdf
  ...
covers/
  cesifo_wp12622.png    # first-page cover image
  cesifo_wp12621.png
  ...
```

---

## CSV Schema

| Field | Description |
|-------|-------------|
| `paper_no` | Working paper number (e.g. `12622`) |
| `title` | English title |
| `authors` | Author string (semicolon-separated) |
| `year` | Publication year |
| `date` | ISO date (e.g. `2024-11-01`) |
| `jel_codes` | JEL classification codes (e.g. `E52, F41`) |
| `url_alias` | Path component of the detail page URL |
| `detail_url` | Full URL to the paper's detail page on ifo.de |
| `pdf_url` | Direct URL to the PDF file |
| `node_id` | Drupal node ID (internal) |
| `uuid` | UUID of the content node (internal) |
| `fetched_at` | ISO 8601 timestamp when the row was fetched |
| `pdf_downloaded` | `yes` / `no` / `failed` |

---

## Technical Notes

- **ES pagination limit:** Elasticsearch's `max_result_window` defaults to 10,000. The scraper uses `from`-based pagination up to offset 9,900, then switches to `search_after` keyset pagination, which has no upper bound.
- **Non-headless requirement:** Chrome must run in visible (non-headless) mode. Fastly's bot detection checks browser fingerprints; headless Chrome fails the challenge.
- **Session lifetime:** A single Chrome session typically lasts long enough to download several thousand papers before Fastly may re-challenge. `run_loop.py` handles this transparently by restarting.
- **PDF validation:** Every downloaded file is checked for the `%PDF` magic bytes and a minimum size of 10 KB before being written to disk.
- **Tested on:** Chrome 147 / ChromeDriver 147 / Windows 11 / Python 3.11

---

## License

[MIT](LICENSE) — free to use, modify, and distribute.
