#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CESifo Working Papers metadata fetcher.
Pulls the full paper list from ifo.de's Elasticsearch API.
Incremental: papers already in the CSV are skipped; new ones are appended.
"""

import sys
import time
import csv
import re
import requests
from pathlib import Path
from datetime import datetime, timezone

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ============ Config ============
CSV_PATH    = Path("cesifo_papers.csv")
PROXY       = ""     # proxy URL, e.g. "http://127.0.0.1:7890"; leave "" for none
BATCH_SIZE  = 100    # ES page size (max 1000, but 100 is more stable)
DELAY       = 0.5    # seconds between requests
MAX_RETRIES = 3
# ================================

API_URL  = "https://www.ifo.de/api-proxy/search/prod-ifo-content-publication-en/_search"
BASE_URL = "https://www.ifo.de"

HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://www.ifo.de/en/cesifo/publications/cesifo-working-papers",
}

CSV_FIELDS = [
    "paper_no", "title", "authors", "year", "date", "jel_codes",
    "url_alias", "detail_url", "pdf_url", "node_id", "uuid",
    "fetched_at", "pdf_downloaded",
]


def _proxies():
    return {"https": PROXY, "http": PROXY} if PROXY else {}


def build_query(from_: int, size: int) -> dict:
    return {
        "size": size,
        "_source": {
            "includes": [
                "id", "uuid", "label", "url_alias", "publication_year",
                "field_artikelnummer", "field_autoren_alt", "field_autor",
                "field_date", "field_jel_codes", "boost_date",
            ]
        },
        "from": from_,
        "sort": [{"field_artikelnummer.keyword": "desc"}],
        "query": {
            "function_score": {
                "functions": [{"weight": 1, "filter": {"terms": {"bundle": ["veroeffentlichung"]}}}],
                "query": {
                    "bool": {
                        "must": {
                            "bool": {
                                "must": [
                                    {"bool": {"must_not": {"match": {"id": 37966}}}},
                                    {"bool": {"must": [{"match": {"field_series.target_id": 34833}}]}},
                                ]
                            }
                        }
                    }
                },
                "score_mode": "multiply",
                "boost_mode": "sum",
                "boost": 10,
            }
        },
        "track_total_hits": True,
    }


def extract_paper_no(artikelnummer: str) -> str:
    if not artikelnummer:
        return ""
    m = re.search(r"(\d+)$", str(artikelnummer))
    if m:
        raw = m.group(1)
        if len(raw) >= 5:
            return str(int(raw[-5:]))
    return str(artikelnummer)


def parse_hit(hit: dict) -> dict:
    src = hit["_source"]
    paper_no = extract_paper_no(str(src.get("field_artikelnummer", "")))
    url_alias = src.get("url_alias", "")
    boost_date = src.get("boost_date", {})
    authors = src.get("field_autoren_alt", "")
    if not authors:
        authors = " / ".join(
            a.get("label", "") for a in src.get("field_autor", []) if isinstance(a, dict)
        )
    return {
        "paper_no": paper_no,
        "title": src.get("label", ""),
        "authors": authors,
        "year": str(src.get("publication_year", "")),
        "date": boost_date.get("date", "") if isinstance(boost_date, dict) else "",
        "jel_codes": src.get("field_jel_codes", ""),
        "url_alias": url_alias,
        "detail_url": BASE_URL + url_alias if url_alias else "",
        "pdf_url": f"{BASE_URL}/DocDL/cesifo1_wp{paper_no}.pdf" if paper_no else "",
        "node_id": str(src.get("id", "")),
        "uuid": src.get("uuid", ""),
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pdf_downloaded": "no",
    }


def fetch_batch(from_: int, size: int) -> tuple[list[dict], int]:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(
                API_URL, json=build_query(from_, size),
                headers=HEADERS, proxies=_proxies(), timeout=30,
            )
            r.raise_for_status()
            data = r.json()
            return [parse_hit(h) for h in data["hits"]["hits"]], data["hits"]["total"]["value"]
        except Exception as e:
            print(f"  [retry {attempt}/{MAX_RETRIES}] from={from_}: {e}")
            time.sleep(2 * attempt)
    return [], 0


def fetch_batch_search_after(search_after_val: str, size: int) -> tuple[list[dict], list, int]:
    q = build_query(0, size)
    del q["from"]
    q["search_after"] = [search_after_val]
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(API_URL, json=q, headers=HEADERS, proxies=_proxies(), timeout=30)
            r.raise_for_status()
            data = r.json()
            raw_hits = data["hits"]["hits"]
            return (
                [parse_hit(h) for h in raw_hits],
                raw_hits[-1]["sort"] if raw_hits else [],
                data["hits"]["total"]["value"],
            )
        except Exception as e:
            print(f"  [retry {attempt}/{MAX_RETRIES}] search_after={search_after_val}: {e}")
            time.sleep(2 * attempt)
    return [], [], 0


def get_sort_at_offset(offset: int) -> str:
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(
                API_URL, json=build_query(offset, 1),
                headers=HEADERS, proxies=_proxies(), timeout=30,
            )
            r.raise_for_status()
            hits = r.json()["hits"]["hits"]
            if hits:
                return hits[-1].get("sort", [""])[0]
        except Exception as e:
            print(f"  [retry {attempt}/{MAX_RETRIES}] get_offset={offset}: {e}")
            time.sleep(2 * attempt)
    return ""


def load_existing() -> set[str]:
    if not CSV_PATH.exists():
        return set()
    with open(CSV_PATH, "r", encoding="utf-8", newline="") as f:
        return {row["paper_no"] for row in csv.DictReader(f) if row.get("paper_no")}


def append_csv(rows: list[dict]) -> None:
    write_header = not CSV_PATH.exists()
    with open(CSV_PATH, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            w.writeheader()
        w.writerows(rows)


def main():
    print("=" * 60)
    print("CESifo Working Papers Metadata Fetcher")
    print("=" * 60)

    existing = load_existing()
    print(f"Existing papers in CSV: {len(existing)}")

    _, total = fetch_batch(0, 1)
    if not total:
        print("Could not fetch total paper count, exiting")
        return
    print(f"API reports total papers: {total}")

    MAX_FROM = 9900  # ES max_result_window=10000
    new_rows = []
    skipped = 0
    consecutive_old = 0

    skip_phase1 = len(existing) > MAX_FROM and len(existing) < total - 50
    start_from = 0
    if not skip_phase1 and existing:
        min_nos = [int(n) for n in existing if n.isdigit()]
        if min_nos and min(min_nos) > 100 and len(existing) < total - 50:
            start_from = min(len(existing), MAX_FROM)

    if skip_phase1:
        print(f"CSV has {len(existing)} > MAX_FROM, jumping directly to search_after")

    # Phase 1: from-based pagination
    for from_ in range(start_from, (MAX_FROM + BATCH_SIZE) if not skip_phase1 else 0, BATCH_SIZE):
        hits, _ = fetch_batch(from_, BATCH_SIZE)
        if not hits:
            time.sleep(2)
            continue

        batch_new = [p for p in hits if p["paper_no"] not in existing]
        batch_old = len(hits) - len(batch_new)

        if batch_new:
            for p in batch_new:
                existing.add(p["paper_no"])
            append_csv(batch_new)
            new_rows.extend(batch_new)
            consecutive_old = 0
            print(f"  [from {from_+len(hits)}/{total}] +{len(batch_new)} | No.{batch_new[0]['paper_no']}~{batch_new[-1]['paper_no']}")
        else:
            consecutive_old += batch_old
            print(f"  [from {from_+len(hits)}/{total}] all old ({batch_old}), streak: {consecutive_old}")

        if len(existing) > 1000 and consecutive_old >= 300:
            print("  Incremental exit: 300 consecutive old papers")
            break

        time.sleep(DELAY)

    # Phase 2: search_after pagination (ES offset > 9900)
    if skip_phase1 or total > MAX_FROM + BATCH_SIZE:
        print("\nSwitching to search_after mode...")
        pivot_offset = (len(existing) - 1) if skip_phase1 else MAX_FROM
        pivot_sort = get_sort_at_offset(pivot_offset)
        if not pivot_sort:
            print("  Could not get search_after pivot, aborting phase 2")
        else:
            consecutive_old = 0
            fetched = MAX_FROM + BATCH_SIZE
            while True:
                hits, last_sort, _ = fetch_batch_search_after(pivot_sort, BATCH_SIZE)
                if not hits:
                    break

                batch_new = [p for p in hits if p["paper_no"] not in existing]
                batch_old = len(hits) - len(batch_new)
                fetched += len(hits)

                if batch_new:
                    for p in batch_new:
                        existing.add(p["paper_no"])
                    append_csv(batch_new)
                    new_rows.extend(batch_new)
                    consecutive_old = 0
                    print(f"  [sa {fetched}/{total}] +{len(batch_new)} | No.{batch_new[0]['paper_no']}~{batch_new[-1]['paper_no']}")
                else:
                    consecutive_old += batch_old
                    print(f"  [sa {fetched}/{total}] all old ({batch_old}), streak: {consecutive_old}")

                if len(existing) > 1000 and consecutive_old >= 300:
                    break
                if not last_sort:
                    break
                pivot_sort = last_sort[0]
                time.sleep(DELAY)

    print(f"\nNew: {len(new_rows)} | Skipped: {skipped} | CSV total: {len(existing)}")
    print("Done!")


if __name__ == "__main__":
    main()
