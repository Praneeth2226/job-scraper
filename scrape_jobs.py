#!/usr/bin/env python3
"""
Job Search Aggregator — Google Search based
Finds fresher/entry-level Data Science, AI, and ML jobs
by querying Google with site-specific filters for major job boards.

Usage:
    python scrape_jobs.py                # Run with default config
    python scrape_jobs.py --config my.yaml  # Custom config
    python scrape_jobs.py --days 1       # Override recency filter
"""

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote_plus, urlparse, parse_qs, unquote

import requests
from bs4 import BeautifulSoup
import yaml

SCRIPT_DIR = Path(__file__).resolve().parent

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(path: str | None = None) -> dict:
    config_path = Path(path) if path else SCRIPT_DIR / "config.yaml"
    if not config_path.exists():
        print(f"[ERROR] Config not found: {config_path}")
        sys.exit(1)
    with open(config_path) as f:
        return yaml.safe_load(f)

# ---------------------------------------------------------------------------
# Google Search
# ---------------------------------------------------------------------------

GOOGLE_SEARCH_URL = "https://www.google.com/search"

def build_queries(config: dict) -> list[dict]:
    """Build Google search queries from config combinations."""
    queries = []
    roles = config.get("roles", [])
    exp_keywords = config.get("experience_keywords", [])
    locations = config.get("locations", [])
    sites = config.get("job_sites", {})

    # We don't want to explode the query count too much.
    # Strategy: for each site, combine (role + top exp keyword + location).
    # Pick 2 experience keywords to keep queries manageable.
    top_exp = exp_keywords[:2] if exp_keywords else [""]

    for site_key, site_cfg in sites.items():
        if not site_cfg.get("enabled", True):
            continue
        site_domain = site_cfg["site"]
        label = site_cfg.get("label", site_key)

        for role in roles:
            for location in locations:
                for exp in top_exp:
                    # Build query string
                    parts = [f'site:{site_domain}', f'"{role}"']
                    if exp:
                        parts.append(f'"{exp}"')
                    if location.lower() != "remote":
                        parts.append(f'"{location}"')
                    else:
                        parts.append("remote")
                    query_str = " ".join(parts)
                    queries.append({
                        "query": query_str,
                        "site": label,
                        "role": role,
                        "location": location,
                    })

    # Deduplicate queries (same query string)
    seen = set()
    unique = []
    for q in queries:
        if q["query"] not in seen:
            seen.add(q["query"])
            unique.append(q)
    return unique


def google_search(query: str, config: dict, session: requests.Session) -> list[dict]:
    """Execute a single Google search and parse results."""
    search_cfg = config.get("search", {})
    user_agents = search_cfg.get("user_agents", [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    ])
    recency = search_cfg.get("recency_days")

    params = {
        "q": query,
        "num": search_cfg.get("results_per_query", 10),
        "hl": "en",
    }
    # Recency filter
    if recency:
        tbs_map = {1: "qdr:d", 7: "qdr:w", 30: "qdr:m"}
        if recency in tbs_map:
            params["tbs"] = tbs_map[recency]

    headers = {
        "User-Agent": random.choice(user_agents),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "DNT": "1",
        "Referer": "https://www.google.com/",
    }

    try:
        resp = session.get(GOOGLE_SEARCH_URL, params=params, headers=headers, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  [WARN] Request failed: {e}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    results = []

    # Parse Google search result blocks
    for g in soup.select("div.g, div[data-sokoban-container]"):
        link_el = g.select_one("a[href]")
        if not link_el:
            continue
        url = link_el.get("href", "")
        # Skip Google's own links
        if not url.startswith("http") or "google.com" in url:
            continue

        title_el = g.select_one("h3")
        title = title_el.get_text(strip=True) if title_el else ""

        snippet_el = g.select_one("div[data-sncf], div.VwiC3b, span.aCOpRe, div[style='-webkit-line-clamp:2']")
        snippet = snippet_el.get_text(strip=True) if snippet_el else ""

        # Try to find a date string in the snippet
        date_str = extract_date(snippet) or extract_date(g.get_text())

        if title or url:
            results.append({
                "title": title,
                "url": clean_url(url),
                "snippet": snippet[:300],
                "date": date_str,
            })

    # Fallback: parse from <a> tags if div.g didn't work (Google changes layout)
    if not results:
        for a in soup.select("a[href]"):
            href = a.get("href", "")
            # Google wraps results in /url?q=...
            if href.startswith("/url?"):
                parsed = parse_qs(urlparse(href).query)
                actual_url = parsed.get("q", [""])[0]
                if actual_url and "google.com" not in actual_url:
                    title = a.get_text(strip=True)
                    if title and len(title) > 10:
                        results.append({
                            "title": title,
                            "url": clean_url(actual_url),
                            "snippet": "",
                            "date": None,
                        })

    return results


def clean_url(url: str) -> str:
    """Remove tracking params from URLs."""
    parsed = urlparse(url)
    # For LinkedIn, keep the base job URL
    if "linkedin.com" in parsed.netloc:
        # Strip query params
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    return url


def extract_date(text: str) -> str | None:
    """Try to find a relative or absolute date in text."""
    if not text:
        return None
    text_lower = text.lower()

    # Relative dates
    relative_patterns = [
        (r"(\d+)\s*hours?\s*ago", "hours"),
        (r"(\d+)\s*days?\s*ago", "days"),
        (r"(\d+)\s*weeks?\s*ago", "weeks"),
        (r"just\s*now", "now"),
        (r"today", "today"),
        (r"yesterday", "yesterday"),
    ]
    now = datetime.now(timezone.utc)
    for pattern, unit in relative_patterns:
        m = re.search(pattern, text_lower)
        if m:
            if unit == "now" or unit == "today":
                return now.strftime("%Y-%m-%d")
            elif unit == "yesterday":
                return (now - timedelta(days=1)).strftime("%Y-%m-%d")
            else:
                val = int(m.group(1))
                delta_map = {"hours": timedelta(hours=val), "days": timedelta(days=val), "weeks": timedelta(weeks=val)}
                return (now - delta_map[unit]).strftime("%Y-%m-%d")

    # Absolute dates (e.g., "Jan 15, 2024" or "15 Jan 2024")
    abs_patterns = [
        r"(\w{3,9}\s+\d{1,2},?\s+\d{4})",
        r"(\d{1,2}\s+\w{3,9}\s+\d{4})",
    ]
    for pattern in abs_patterns:
        m = re.search(pattern, text)
        if m:
            return m.group(1)

    return None

# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

def load_seen(config: dict) -> set:
    dedup_cfg = config.get("dedup", {})
    if not dedup_cfg.get("skip_seen", True):
        return set()
    seen_file = SCRIPT_DIR / dedup_cfg.get("seen_file", "output/.seen_urls.json")
    if seen_file.exists():
        try:
            data = json.loads(seen_file.read_text())
            return set(data)
        except Exception:
            return set()
    return set()


def save_seen(seen: set, config: dict):
    dedup_cfg = config.get("dedup", {})
    seen_file = SCRIPT_DIR / dedup_cfg.get("seen_file", "output/.seen_urls.json")
    seen_file.parent.mkdir(parents=True, exist_ok=True)
    seen_file.write_text(json.dumps(sorted(seen), indent=2))

# ---------------------------------------------------------------------------
# Company extraction heuristics
# ---------------------------------------------------------------------------

def extract_company(title: str, url: str, site: str) -> str:
    """Best-effort company extraction from title/URL."""
    # LinkedIn titles often: "Job Title at Company - LinkedIn"
    if "linkedin" in site.lower():
        m = re.search(r"\bat\s+(.+?)(?:\s*[-–|]|$)", title, re.IGNORECASE)
        if m:
            return m.group(1).strip().rstrip(" -–|")

    # Naukri: "Job Title - Company - Naukri.com"
    if "naukri" in site.lower():
        parts = re.split(r"\s*[-–|]\s*", title)
        if len(parts) >= 2:
            # Last part is usually "Naukri.com", second-to-last is company
            candidate = parts[-2] if "naukri" in parts[-1].lower() else parts[-1]
            if candidate and "naukri" not in candidate.lower():
                return candidate.strip()

    # Indeed: "Job Title - Company - Location | Indeed.com"
    if "indeed" in site.lower():
        parts = re.split(r"\s*[-–|]\s*", title)
        if len(parts) >= 2:
            for p in parts[1:]:
                if "indeed" not in p.lower() and len(p) > 2:
                    return p.strip()

    # Generic: try "at Company" or "- Company -"
    m = re.search(r"\bat\s+(.+?)(?:\s*[-–|]|$)", title, re.IGNORECASE)
    if m:
        return m.group(1).strip().rstrip(" -–|")

    parts = re.split(r"\s*[-–|]\s*", title)
    if len(parts) >= 2:
        # Return second part as company guess
        return parts[1].strip()

    return "Unknown"

# ---------------------------------------------------------------------------
# Location extraction
# ---------------------------------------------------------------------------

def extract_location(title: str, snippet: str, search_location: str) -> str:
    """Try to find location from content, fall back to search location."""
    text = f"{title} {snippet}".lower()
    locations_map = {
        "bangalore": "Bangalore",
        "bengaluru": "Bangalore",
        "hyderabad": "Hyderabad",
        "chennai": "Chennai",
        "mumbai": "Mumbai",
        "delhi": "Delhi",
        "pune": "Pune",
        "remote": "Remote",
        "work from home": "Remote",
        "wfh": "Remote",
    }
    found = []
    for key, display in locations_map.items():
        if key in text:
            found.append(display)
    if found:
        return ", ".join(sorted(set(found)))
    return search_location

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def save_json(jobs: list[dict], output_dir: Path, date_str: str):
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"jobs_{date_str}.json"
    with open(path, "w") as f:
        json.dump(jobs, f, indent=2, ensure_ascii=False)
    print(f"\n[OK] JSON saved: {path}")
    return path


def save_markdown(jobs: list[dict], output_dir: Path, date_str: str, config: dict):
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"digest_{date_str}.md"

    # Group by site
    by_site = {}
    for job in jobs:
        site = job.get("source", "Other")
        by_site.setdefault(site, []).append(job)

    lines = [
        f"# 📋 Job Search Digest — {date_str}",
        "",
        f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"**Total jobs found:** {len(jobs)}",
        f"**Target:** Data Science / AI / ML — Fresher / Entry Level",
        "",
        "---",
        "",
    ]

    if not jobs:
        lines.append("_No new jobs found today. Try adjusting search filters or recency window._")
    else:
        # Summary table
        lines.append("## Summary")
        lines.append("")
        lines.append("| Source | Count |")
        lines.append("|--------|-------|")
        for site, site_jobs in sorted(by_site.items()):
            lines.append(f"| {site} | {len(site_jobs)} |")
        lines.append("")
        lines.append("---")
        lines.append("")

        # Jobs by source
        for site, site_jobs in sorted(by_site.items()):
            lines.append(f"## {site}")
            lines.append("")
            for job in site_jobs:
                title = job.get("title", "Untitled")
                company = job.get("company", "Unknown")
                location = job.get("location", "—")
                url = job.get("url", "#")
                date = job.get("date", "—")
                snippet = job.get("snippet", "")
                role = job.get("role", "")

                lines.append(f"### [{title}]({url})")
                lines.append(f"- **Company:** {company}")
                lines.append(f"- **Location:** {location}")
                lines.append(f"- **Role Category:** {role}")
                if date and date != "—":
                    lines.append(f"- **Posted:** {date}")
                if snippet:
                    lines.append(f"- **Description:** {snippet}")
                lines.append("")
            lines.append("---")
            lines.append("")

    with open(path, "w") as f:
        f.write("\n".join(lines))
    print(f"[OK] Markdown digest saved: {path}")
    return path


def cleanup_old(output_dir: Path, keep_last: int = 30):
    """Remove old digest/json files beyond keep_last."""
    for prefix in ("digest_", "jobs_"):
        files = sorted(output_dir.glob(f"{prefix}*.{'md' if 'digest' in prefix else 'json'}"))
        if len(files) > keep_last:
            for f in files[:-keep_last]:
                f.unlink()
                print(f"  [CLEANUP] Removed old file: {f.name}")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(config: dict, cli_days: int | None = None):
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    output_dir = SCRIPT_DIR / config.get("output", {}).get("dir", "output")

    if cli_days is not None:
        config.setdefault("search", {})["recency_days"] = cli_days

    print("=" * 60)
    print(f"  Job Search Aggregator — {date_str}")
    print("=" * 60)

    queries = build_queries(config)
    print(f"\n[INFO] Generated {len(queries)} search queries")

    # Limit to avoid hammering Google
    MAX_QUERIES = 50
    if len(queries) > MAX_QUERIES:
        print(f"[WARN] Capping at {MAX_QUERIES} queries (from {len(queries)})")
        random.shuffle(queries)
        queries = queries[:MAX_QUERIES]

    seen = load_seen(config)
    initial_seen = len(seen)
    search_cfg = config.get("search", {})
    delay_min = search_cfg.get("delay_min", 3)
    delay_max = search_cfg.get("delay_max", 7)

    all_jobs = []
    session = requests.Session()

    for i, q in enumerate(queries, 1):
        query_str = q["query"]
        print(f"\n[{i}/{len(queries)}] {query_str}")

        results = google_search(query_str, config, session)
        print(f"  → {len(results)} raw results")

        for r in results:
            url = r["url"]
            if url in seen:
                continue
            seen.add(url)

            job = {
                "title": r["title"],
                "url": url,
                "snippet": r["snippet"],
                "date": r["date"],
                "source": q["site"],
                "role": q["role"],
                "location": extract_location(r["title"], r["snippet"], q["location"]),
                "company": extract_company(r["title"], url, q["site"]),
                "search_query": query_str,
                "found_at": datetime.now(timezone.utc).isoformat(),
            }
            all_jobs.append(job)

        # Respectful delay between requests
        if i < len(queries):
            delay = random.uniform(delay_min, delay_max)
            print(f"  (waiting {delay:.1f}s)")
            time.sleep(delay)

    # Deduplicate by URL
    unique_jobs = {}
    for job in all_jobs:
        url_key = job["url"].rstrip("/").lower()
        if url_key not in unique_jobs:
            unique_jobs[url_key] = job
    all_jobs = list(unique_jobs.values())

    print(f"\n[RESULT] {len(all_jobs)} new unique jobs found (was tracking {initial_seen} seen URLs)")

    # Save outputs
    save_json(all_jobs, output_dir, date_str)
    save_markdown(all_jobs, output_dir, date_str, config)
    save_seen(seen, config)

    # Cleanup old files
    keep = config.get("output", {}).get("keep_last", 30)
    cleanup_old(output_dir, keep)

    print(f"\n✅ Done! Check {output_dir}/digest_{date_str}.md")
    return all_jobs


def main():
    parser = argparse.ArgumentParser(description="Job Search Aggregator")
    parser.add_argument("--config", type=str, help="Path to config.yaml")
    parser.add_argument("--days", type=int, help="Override recency filter (1, 7, 30)")
    args = parser.parse_args()

    config = load_config(args.config)
    run(config, args.days)


if __name__ == "__main__":
    main()
