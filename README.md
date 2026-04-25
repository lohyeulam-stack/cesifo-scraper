# CESifo Working Papers Scraper

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/)

A bulk scraper for [CESifo Working Papers](https://www.ifo.de/en/cesifo/publications/cesifo-working-papers) (~12,600 papers). Bypasses Fastly CDN's JS Challenge using real Chrome via `undetected-chromedriver`.

---

## Features

- **Full metadata fetch** via ifo.de's internal Elasticsearch API (all ~12,600 papers)
- **PDF download** bypassing Fastly CDN JS Challenge — no API key required
- **Incremental** — safely re-run at any time; already-done items are skipped
- **Auto-retry loop** — restarts the downloader on crash until everything is done
- **Cover image extraction** — renders the first PDF page to PNG (for social sharing, etc.)

---

## How the Fastly bypass works

ifo.de protects its PDF downloads with **Fastly CDN JS Challenge**. A direct `requests.get(pdf_url)` returns a ~3 KB HTML challenge page instead of the PDF.

**The solution:**

1. Launch a real, visible Chrome window (non-headless) via `undetected-chromedriver`
2. Navigate to the ifo.de homepage — Chrome executes the JS Challenge and establishes a valid session (~8 s)
3. Use `driver.execute_async_script` to run `fetch()` _inside_ the browser context, inheriting the session cookies
4. The `fetch()` call returns an `ArrayBuffer`, which is base64-encoded and handed back to Python

```python
result = driver.execute_async_script("""
    const [url, callback] = arguments;
    fetch(url, {
        credentials: 'include',
        headers: { 'Accept': 'application/pdf,*/*' }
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

data = base64.b64decode(result)   # valid PDF bytes
```

---

## Proxy / CDP 502 fix

If your system has an HTTP proxy set (e.g. Clash via `http_proxy=http://127.0.0.1:7890`), the ChromeDriver↔Chrome DevTools Protocol communication on `http://localhost:<PORT>` gets routed through the proxy and returns **502**.

Fix — must be applied **before** `import undetected_chromedriver`:

```python
import os
os.environ.setdefault("no_proxy", "localhost,127.0.0.1")
os.environ.setdefault("NO_PROXY", "localhost,127.0.0.1")
```

---

## Prerequisites

- Python 3.11+
- Google Chrome (match the `CHROME_VER` config to your installed version)
- ChromeDriver matching your Chrome version — download from https://chromedriver.chromium.org/

```bash
pip install requests undetected-chromedriver pymupdf
```

---

## Configuration

Edit the config block at the top of `download_pdfs.py`:

```python
CSV_PATH     = Path("cesifo_papers.csv")
PDF_DIR      = Path("pdfs")
CHROMEDRIVER = Path(r"C:\path\to\chromedriver.exe")   # path to your chromedriver binary
CHROME_VER   = 147       # your Chrome major version number
PROXY        = "http://127.0.0.1:7890"   # set "" if you don't use a proxy
```

And in `fetch_papers.py`:

```python
CSV_PATH = Path("cesifo_papers.csv")
PROXY    = ""   # proxy URL or "" for none
```

---

## Usage

```bash
# Step 1 — fetch metadata for all ~12,600 papers → cesifo_papers.csv
python fetch_papers.py

# Step 2 — download PDFs (auto-restarts on crash until all done)
python run_loop.py

# Step 3 — extract cover images (first page of each PDF → covers/*.png)
python extract_covers.py --dpi 150
```

### Output structure

```
cesifo_papers.csv       # metadata + per-paper download status
pdfs/
  cesifo_wp12622.pdf
  cesifo_wp12621.pdf
  ...
covers/
  cesifo_wp12622.png
  ...
```

### CSV fields

| Field | Description |
|-------|-------------|
| `paper_no` | Working paper number (e.g. `12622`) |
| `title` | English title |
| `authors` | Author string |
| `year` | Publication year |
| `date` | ISO date |
| `jel_codes` | JEL classification codes |
| `pdf_url` | Direct PDF link |
| `pdf_downloaded` | `yes` / `no` / `failed` |

---

## Technical notes

- The Elasticsearch API uses `field_artikelnummer` for sorting. ES limits `from`-based pagination to 10,000 results (`max_result_window`); the scraper automatically switches to `search_after` pagination past offset 9,900.
- Chrome must run in **visible (non-headless) mode** to pass Fastly's bot detection.
- Tested on Chrome 147 / Windows 11.

---

## License

[MIT](LICENSE) — free to use, modify, and distribute.
