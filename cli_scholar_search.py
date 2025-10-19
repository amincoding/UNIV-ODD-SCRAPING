import argparse
import time
import random
from typing import Dict, Optional, List
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from browser_manager import GoogleScholarBrowserScraper
from scholarly import scholarly


def gen_name_variations(name: str) -> List[str]:
    name = name.strip()
    parts = name.split()
    variations = {name}
    # Basic reorderings
    if len(parts) >= 2:
        variations.add(" ".join(parts))
        variations.add(" ".join(reversed(parts)))
    # Common swap for first/middle
    if len(parts) == 3:
        first, middle, last = parts
        variations.add(f"{first} {last}")
        variations.add(f"{first} {middle} {last}")
        variations.add(f"{last} {first} {middle}")
        variations.add(f"{last} {first}")
    # Initials
    if len(parts) >= 2:
        initials = " ".join([p[0] for p in parts[:-1]])
        variations.add(f"{parts[-1]} {initials}")
        variations.add(f"{initials} {parts[-1]}")
    # Quoted exact
    variations.add(f'"{name}"')
    return [v for v in variations if v]


def try_browser(author_name: str, since_year_label: str = "Since 2020") -> Optional[Dict]:
    scraper = GoogleScholarBrowserScraper(headless=True)
    try:
        # Search profile via Scholar authors page
        profile_url = scraper.search_author_profile(author_name)
        if not profile_url:
            return None
        data = scraper.scrape_profile_data(profile_url)
        return data
    finally:
        scraper.close()


def compute_since_metrics_from_scholarly(author: Dict, since_year: int = 2020) -> Dict:
    # Ensure publications are filled
    pubs = []
    try:
        pubs = list(scholarly.fill(author, sections=["basics", "indices", "coauthors", "publications"]).get("publications", []))
    except Exception:
        # Fallback to whatever author dict already has
        pubs = author.get("publications", []) or []

    citations_all = 0
    citations_since = 0
    citations_list_since = []
    for p in pubs:
        bib = p.get("bib", {})
        year = bib.get("pub_year") or bib.get("year")
        try:
            year = int(year) if year else None
        except Exception:
            year = None
        c = p.get("num_citations") or 0
        try:
            c = int(c)
        except Exception:
            c = 0
        citations_all += c
        if year is not None and year >= since_year:
            citations_since += c
            citations_list_since.append(c)

    # h-index since: largest h where at least h pubs have >= h citations
    citations_list_since.sort(reverse=True)
    h_since = 0
    for i, c in enumerate(citations_list_since, start=1):
        if c >= i:
            h_since = i
        else:
            break
    # i10-index since: count pubs in since range with >= 10 citations
    i10_since = sum(1 for c in citations_list_since if c >= 10)

    return {
        "total_citations": citations_all,
        "total_citations_since": citations_since,
        "h_index_since": h_since,
        "i10_index_since": i10_since,
    }


def try_scholarly(author_name: str) -> Optional[Dict]:
    try:
        search = scholarly.search_author(author_name)
        candidate = next(search, None)
        if not candidate:
            return None
        # Fill basic indices
        filled = scholarly.fill(candidate)
        profile = {
            "name": filled.get("name", ""),
            "affiliation": filled.get("affiliation", ""),
            "domain": filled.get("interests", []),
            "total_citations": int(filled.get("citedby", 0) or 0),
            "h_index": int(filled.get("hindex", 0) or 0),
            "i10_index": int(filled.get("i10index", 0) or 0),
            "co_authors": [a.get("name") for a in filled.get("coauthors", [])],
        }
        since_metrics = compute_since_metrics_from_scholarly(filled, since_year=2020)
        profile.update(since_metrics)
        profile["since_label"] = "Since 2020"
        return profile
    except Exception:
        return None


def matches_target(stats: Dict, target: Dict) -> bool:
    return (
        stats.get("total_citations") == target.get("total_citations") and
        stats.get("total_citations_since") == target.get("total_citations_since") and
        stats.get("h_index") == target.get("h_index") and
        stats.get("h_index_since") == target.get("h_index_since") and
        stats.get("i10_index") == target.get("i10_index") and
        stats.get("i10_index_since") == target.get("i10_index_since") and
        (stats.get("since_label") or "").lower() == target.get("since_label", "").lower()
    )


def try_profile_url(url: str) -> Optional[Dict]:
    """Fetch a direct Google Scholar profile URL via requests and parse metrics."""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                          'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36'
        }
        resp = requests.get(url, headers=headers, timeout=20)
        if resp.status_code != 200:
            print(f"Profile URL fetch status: {resp.status_code}")
            return None
        text_lower = resp.text.lower()
        if any(k in text_lower for k in ['captcha', 'unusual traffic', 'automated requests']):
            print("CAPTCHA/traffic block detected in profile fetch.")
            return None
        soup = BeautifulSoup(resp.text, 'html.parser')
        citation_table = soup.find('table', {'id': 'gsc_rsb_st'})
        if not citation_table:
            return None
        # Parse header for since label
        header_row = citation_table.find('tr')
        since_label = None
        if header_row:
            hdr_cells = [th.get_text().strip() for th in header_row.find_all('th')]
            if len(hdr_cells) >= 3:
                since_label = hdr_cells[2]
        out = {
            'since_label': since_label or 'Since N',
            'total_citations': 0,
            'total_citations_since': 0,
            'h_index': 0,
            'h_index_since': 0,
            'i10_index': 0,
            'i10_index_since': 0
        }
        # Parse metric rows
        for row in citation_table.find_all('tr')[1:]:
            cells = row.find_all('td')
            if len(cells) >= 2:
                metric_name = cells[0].get_text().strip().lower()
                all_val_text = cells[1].get_text().strip()
                since_val_text = cells[2].get_text().strip() if len(cells) >= 3 else '0'
                def to_int_safe(s):
                    try:
                        return int(s)
                    except:
                        return 0
                all_val = to_int_safe(all_val_text)
                since_val = to_int_safe(since_val_text)
                if metric_name.startswith('citations'):
                    out['total_citations'] = all_val
                    out['total_citations_since'] = since_val
                elif metric_name.startswith('h-index') or 'h-index' in metric_name:
                    out['h_index'] = all_val
                    out['h_index_since'] = since_val
                elif metric_name.startswith('i10-index') or 'i10-index' in metric_name:
                    out['i10_index'] = all_val
                    out['i10_index_since'] = since_val
        return out
    except Exception as e:
        print(f"Error parsing profile via URL: {e}")
        return None


# ZenRows integrations

def try_profile_url_via_zenrows(api_key: str, profile_url: str) -> Optional[Dict]:
    """Fetch a Scholar profile via ZenRows API and parse metrics."""
    try:
        zen_api = f"https://api.zenrows.com/v1/?apikey={api_key}&url={quote(profile_url, safe='')}"
        resp = requests.get(zen_api, timeout=30)
        if resp.status_code != 200:
            print(f"ZenRows profile fetch status: {resp.status_code}")
            return None
        text_lower = resp.text.lower()
        if any(k in text_lower for k in ['captcha', 'unusual traffic', 'automated requests']):
            print("CAPTCHA/traffic block detected in ZenRows profile fetch.")
            return None
        soup = BeautifulSoup(resp.text, 'html.parser')
        citation_table = soup.find('table', {'id': 'gsc_rsb_st'})
        if not citation_table:
            return None
        header_row = citation_table.find('tr')
        since_label = None
        if header_row:
            hdr_cells = [th.get_text().strip() for th in header_row.find_all('th')]
            if len(hdr_cells) >= 3:
                since_label = hdr_cells[2]
        out = {
            'since_label': since_label or 'Since N',
            'total_citations': 0,
            'total_citations_since': 0,
            'h_index': 0,
            'h_index_since': 0,
            'i10_index': 0,
            'i10_index_since': 0
        }
        for row in citation_table.find_all('tr')[1:]:
            cells = row.find_all('td')
            if len(cells) >= 2:
                metric_name = cells[0].get_text().strip().lower()
                all_val_text = cells[1].get_text().strip()
                since_val_text = cells[2].get_text().strip() if len(cells) >= 3 else '0'
                def to_int_safe(s):
                    try:
                        return int(s)
                    except:
                        return 0
                all_val = to_int_safe(all_val_text)
                since_val = to_int_safe(since_val_text)
                if metric_name.startswith('citations'):
                    out['total_citations'] = all_val
                    out['total_citations_since'] = since_val
                elif metric_name.startswith('h-index') or 'h-index' in metric_name:
                    out['h_index'] = all_val
                    out['h_index_since'] = since_val
                elif metric_name.startswith('i10-index') or 'i10-index' in metric_name:
                    out['i10_index'] = all_val
                    out['i10_index_since'] = since_val
        return out
    except Exception as e:
        print(f"Error parsing profile via ZenRows: {e}")
        return None


def search_author_profile_via_zenrows(api_key: str, author_name: str) -> Optional[str]:
    """Search Scholar authors page via ZenRows and return first profile URL."""
    try:
        search_url = f"https://scholar.google.com/citations?view_op=search_authors&mauthors={quote(author_name)}&hl=en"
        zen_api = f"https://api.zenrows.com/v1/?apikey={api_key}&url={quote(search_url, safe='')}"
        resp = requests.get(zen_api, timeout=30)
        if resp.status_code != 200:
            print(f"ZenRows author search status: {resp.status_code}")
            return None
        text_lower = resp.text.lower()
        if any(k in text_lower for k in ['captcha', 'unusual traffic', 'automated requests']):
            print("CAPTCHA/traffic block detected in ZenRows author search.")
            return None
        soup = BeautifulSoup(resp.text, 'html.parser')
        # Find first link to a profile
        for a in soup.find_all('a', href=True):
            href = a['href']
            if 'citations?user=' in href:
                # Build absolute URL if needed
                if href.startswith('http'):
                    return href
                else:
                    return f"https://scholar.google.com{href}"
        return None
    except Exception as e:
        print(f"Error searching author via ZenRows: {e}")
        return None


def main():
    parser = argparse.ArgumentParser(description="Terminal-based Google Scholar author search with iterative improvement")
    parser.add_argument("--author", required=True, help="Author full name")
    parser.add_argument("--max-tries", type=int, default=10, help="Max query variations to attempt")
    parser.add_argument("--mode", choices=["auto", "browser", "scholarly", "zenrows"], default="auto", help="Search strategy to use")
    parser.add_argument("--profile-url", help="Direct Google Scholar profile URL (bypasses search)")
    parser.add_argument("--use-zenrows", action="store_true", help="Use ZenRows API for fetching pages")
    parser.add_argument("--zenrows-apikey", help="ZenRows API key")
    # Target stats default to the values requested
    parser.add_argument("--target-total", type=int, default=251)
    parser.add_argument("--target-total-since", type=int, default=184)
    parser.add_argument("--target-h", type=int, default=8)
    parser.add_argument("--target-h-since", type=int, default=7)
    parser.add_argument("--target-i10", type=int, default=4)
    parser.add_argument("--target-i10-since", type=int, default=3)
    parser.add_argument("--since-label", default="Since 2020")

    args = parser.parse_args()

    target = {
        "total_citations": args.target_total,
        "total_citations_since": args.target_total_since,
        "h_index": args.target_h,
        "h_index_since": args.target_h_since,
        "i10_index": args.target_i10,
        "i10_index_since": args.target_i10_since,
        "since_label": args.since_label,
    }

    # If direct profile URL is provided, try that first
    if args.profile_url:
        print(f"Direct profile URL provided: {args.profile_url}")
        stats = None
        if args.use_zenrows:
            if not args.zenrows_apikey:
                print("--use-zenrows requires --zenrows-apikey")
            else:
                stats = try_profile_url_via_zenrows(args.zenrows_apikey, args.profile_url)
        else:
            stats = try_profile_url(args.profile_url)
        if stats:
            stats['since_label'] = stats.get('since_label') or args.since_label
            print(f"  Profile URL stats: citations={stats.get('total_citations')} | h={stats.get('h_index')} | i10={stats.get('i10_index')} | since_label={stats.get('since_label')} | since_citations={stats.get('total_citations_since')} | h_since={stats.get('h_index_since')} | i10_since={stats.get('i10_index_since')}")
            print("\n=== Final Result ===")
            print(f"Source: {'profile-url-zenrows' if args.use_zenrows else 'profile-url'}")
            print(f"Citations: All={stats.get('total_citations')} Since={stats.get('total_citations_since')} ({stats.get('since_label')})")
            print(f"h-index: All={stats.get('h_index')} Since={stats.get('h_index_since')}")
            print(f"i10-index: All={stats.get('i10_index')} Since={stats.get('i10_index_since')}")
            if matches_target(stats, target):
                print("Status: MATCHED target stats.")
            else:
                print("Status: DID NOT MATCH target stats.")
            return
        else:
            print("Direct profile fetch failed; falling back to search.")

    name_variants = gen_name_variations(args.author)
    tried = 0
    best: Optional[Dict] = None
    best_source = None

    for variant in name_variants:
        if tried >= args.max_tries:
            break
        tried += 1
        # ZenRows strategy
        if args.mode in ("auto", "zenrows"):
            if not args.zenrows_apikey:
                print("ZenRows mode requires --zenrows-apikey")
            else:
                print(f"[Try {tried}] ZenRows author search: {variant}")
                prof = search_author_profile_via_zenrows(args.zenrows_apikey, variant)
                if prof:
                    stats = try_profile_url_via_zenrows(args.zenrows_apikey, prof)
                    if stats:
                        best = stats
                        best_source = "zenrows"
                        print(f"  Found via zenrows: citations={stats.get('total_citations')} | h={stats.get('h_index')} | i10={stats.get('i10_index')} | since_label={stats.get('since_label')} | since_citations={stats.get('total_citations_since')} | h_since={stats.get('h_index_since')} | i10_since={stats.get('i10_index_since')}")
                        if matches_target(stats, target):
                            print("Matched target via zenrows.")
                            break
            time.sleep(0.8)

        # Browser strategy
        if args.mode in ("auto", "browser"):
            print(f"[Try {tried}] Browser search: {variant}")
            browser_stats = try_browser(variant)
            if browser_stats:
                best = browser_stats
                best_source = "browser"
                print(f"  Found via browser: citations={browser_stats.get('total_citations')} | h={browser_stats.get('h_index')} | i10={browser_stats.get('i10_index')} | since_label={browser_stats.get('since_label')} | since_citations={browser_stats.get('total_citations_since')} | h_since={browser_stats.get('h_index_since')} | i10_since={browser_stats.get('i10_index_since')}")
                if matches_target(browser_stats, target):
                    print("Matched target via browser.")
                    break
            time.sleep(0.8)

        # Scholarly strategy
        if args.mode in ("auto", "scholarly"):
            print(f"[Try {tried}] Scholarly search: {variant}")
            schol_stats = try_scholarly(variant)
            if schol_stats:
                best = schol_stats
                best_source = "scholarly"
                print(f"  Found via scholarly: citations={schol_stats.get('total_citations')} | h={schol_stats.get('h_index')} | i10={schol_stats.get('i10_index')} | since_label={schol_stats.get('since_label')} | since_citations={schol_stats.get('total_citations_since')} | h_since={schol_stats.get('h_index_since')} | i10_since={schol_stats.get('i10_index_since')}")
                if matches_target(schol_stats, target):
                    print("Matched target via scholarly.")
                    break
            time.sleep(0.8)

    print("\n=== Final Result ===")
    if best:
        print(f"Source: {best_source}")
        print(f"Citations: All={best.get('total_citations')} Since={best.get('total_citations_since')} ({best.get('since_label')})")
        print(f"h-index: All={best.get('h_index')} Since={best.get('h_index_since')}")
        print(f"i10-index: All={best.get('i10_index')} Since={best.get('i10_index_since')}")
        if matches_target(best, target):
            print("Status: MATCHED target stats.")
        else:
            print("Status: DID NOT MATCH target stats.")
    else:
        print("No author stats found.")


if __name__ == "__main__":
    main()