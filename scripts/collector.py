"""Polite, robots.txt-compliant daily collector for pcbro.ro listings.

Reads public /sitemaps/categories.xml and paginated /categorii/<slug> pages
(never touching /api/ or disallowed search query paths).
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://pcbro.ro"
CATEGORIES_SITEMAP_URL = f"{BASE_URL}/sitemaps/categories.xml"

FALLBACK_CATEGORY_SLUGS = [
    "placi-video",
    "procesoare",
    "sisteme-pc",
    "laptopuri",
    "placi-de-baza",
    "memorie-ram",
    "stocare",
    "surse-alimentare",
    "carcase",
    "coolere-racire",
    "monitoare",
    "tastaturi",
    "mouse-mousepad",
    "casti-audio",
    "console-gaming",
    "telefoane",
    "tablete",
    "ceasuri",
    "camere-video",
    "jocuri",
    "periferice",
    "servicii-it",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def bucharest_today_iso() -> str:
    """Return today's YYYY-MM-DD date in Europe/Bucharest timezone."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Bucharest")).strftime("%Y-%m-%d")
    except Exception:
        # Fallback for Windows systems without tzdata: compute EU DST (last Sun Mar -> last Sun Oct)
        now_utc = datetime.now(timezone.utc)
        year = now_utc.year
        mar31 = datetime(year, 3, 31, 1, 0, tzinfo=timezone.utc)
        dst_start = mar31 - timedelta(days=(mar31.weekday() + 1) % 7)
        oct31 = datetime(year, 10, 31, 1, 0, tzinfo=timezone.utc)
        dst_end = oct31 - timedelta(days=(oct31.weekday() + 1) % 7)
        offset = timedelta(hours=3 if dst_start <= now_utc < dst_end else 2)
        return (now_utc + offset).strftime("%Y-%m-%d")


def create_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ro-RO,ro;q=0.9,en-US;q=0.8,en;q=0.7",
        }
    )
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def extract_rsc_stream(html: str) -> str:
    """Decode and concatenate Next.js App Router self.__next_f.push string chunks."""
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"((?:\\.|[^"\\])*)"\]\)', html)
    decoded: list[str] = []
    for chunk in chunks:
        try:
            decoded.append(json.loads(f'"{chunk}"'))
        except json.JSONDecodeError:
            decoded.append(chunk)
    # Concatenate with empty string so split tokens across chunks stay intact
    return "".join(decoded)


def extract_listing_urls_from_html(html: str) -> dict[str, str]:
    """Map listing UUID -> full /anunt/<slug>-<uuid> URL found in page HTML."""
    mapping: dict[str, str] = {}
    uuid_pat = re.compile(
        r'(/anunt/[a-z0-9-]*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}))'
    )
    for path, lid in uuid_pat.findall(html):
        if lid not in mapping:
            mapping[lid] = f"{BASE_URL}{path}"
    return mapping


def parse_category_page(html: str, slug: str) -> dict[str, Any]:
    """Extract category name, reported total count, pagination, and listing objects."""
    rsc = extract_rsc_stream(html)
    url_map = extract_listing_urls_from_html(html)

    meta_match = re.search(r'"count":(\d+),"page":(\d+),"totalPages":(\d+)', rsc)
    if meta_match:
        reported_count = int(meta_match.group(1))
        page = int(meta_match.group(2))
        total_pages = int(meta_match.group(3))
    else:
        # Visible-HTML fallback in case Next.js payload shape changes
        vis = re.search(r"(\d+)\s+anunțuri\s+găsite", html)
        reported_count = int(vis.group(1)) if vis else 0
        page = 1
        total_pages = 1

    name_match = re.search(r'"initialCategory":"((?:\\.|[^"\\])*)"', rsc)
    if name_match:
        try:
            category_name = json.loads(f'"{name_match.group(1)}"')
        except json.JSONDecodeError:
            category_name = name_match.group(1)
    else:
        category_name = slug.replace("-", " ").title()

    decoder = json.JSONDecoder()
    listings: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    marker_re = re.compile(
        r'\{"id":"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"'
    )
    for m in marker_re.finditer(rsc):
        start = m.start()
        try:
            obj, _ = decoder.raw_decode(rsc, start)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        lid = obj.get("id")
        if not isinstance(lid, str) or lid in seen_ids:
            continue
        # Only accept full listing cards (must have title and price or category)
        if "title" not in obj or ("price" not in obj and "category" not in obj):
            continue
        seen_ids.add(lid)
        listings.append(
            {
                "id": lid,
                "title": obj.get("title", ""),
                "price": obj.get("price"),
                "condition": obj.get("condition"),
                "category": obj.get("category") or category_name,
                "is_verified": bool(obj.get("is_verified", False)),
                "has_warranty": bool(obj.get("has_warranty", False)),
                "location_city": obj.get("location_city"),
                "location_county": obj.get("location_county"),
                "ai_price_verdict": obj.get("ai_price_verdict"),
                "listing_type": obj.get("listing_type"),
                "url": url_map.get(lid),
            }
        )

    return {
        "slug": slug,
        "name": category_name,
        "reported_count": reported_count,
        "page": page,
        "total_pages": max(total_pages, 1),
        "listings": listings,
    }


def discover_category_slugs(session: requests.Session, timeout: int = 20) -> list[str]:
    """Fetch official category slugs from /sitemaps/categories.xml."""
    try:
        resp = session.get(CATEGORIES_SITEMAP_URL, timeout=timeout)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        slugs: list[str] = []
        for url_el in root.findall("sm:url", ns):
            loc_el = url_el.find("sm:loc", ns)
            if loc_el is not None and loc_el.text and "/categorii/" in loc_el.text:
                slug = loc_el.text.rstrip("/").rsplit("/", 1)[-1]
                if slug and slug not in slugs:
                    slugs.append(slug)
        if slugs:
            return slugs
    except Exception as exc:
        print(f"[warn] Could not read categories sitemap ({exc}); using fallback list.")
    return list(FALLBACK_CATEGORY_SLUGS)


def collect_snapshot(
    *,
    delay_seconds: float = 0.2,
    timeout: int = 25,
    verbose: bool = True,
) -> dict[str, Any]:
    """Collect a full snapshot across all pcbro.ro categories."""
    t0 = time.monotonic()
    run_date = bucharest_today_iso()
    collected_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    session = create_session()

    slugs = discover_category_slugs(session, timeout=timeout)
    if verbose:
        print(f"[collect] Discovered {len(slugs)} categories for {run_date}")

    categories_result: list[dict[str, Any]] = []
    pages_fetched = 0

    for slug in slugs:
        base_cat_url = f"{BASE_URL}/categorii/{slug}"
        resp = session.get(base_cat_url, timeout=timeout)
        resp.raise_for_status()
        pages_fetched += 1
        p1 = parse_category_page(resp.text, slug)

        by_id: dict[str, dict[str, Any]] = {item["id"]: item for item in p1["listings"]}
        total_pages = p1["total_pages"]

        for page_num in range(2, total_pages + 1):
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            page_url = f"{base_cat_url}?page={page_num}"
            resp_p = session.get(page_url, timeout=timeout)
            resp_p.raise_for_status()
            pages_fetched += 1
            parsed = parse_category_page(resp_p.text, slug)
            for item in parsed["listings"]:
                by_id.setdefault(item["id"], item)

        cat_items = list(by_id.values())
        categories_result.append(
            {
                "slug": slug,
                "name": p1["name"],
                "reported_count": p1["reported_count"],
                "total_pages": total_pages,
                "listings": cat_items,
            }
        )
        if verbose:
            print(
                f"  - {slug:<20} {p1['name']:<26} "
                f"reported={p1['reported_count']:>4} fetched={len(cat_items):>4} pages={total_pages}"
            )
        if delay_seconds > 0:
            time.sleep(delay_seconds)

    duration = time.monotonic() - t0
    if verbose:
        total_fetched = len({x["id"] for c in categories_result for x in c["listings"]})
        print(
            f"[collect] Done in {duration:.1f}s | pages={pages_fetched} | "
            f"unique_listings={total_fetched}"
        )

    return {
        "run_date": run_date,
        "collected_at_utc": collected_at_utc,
        "pages_fetched": pages_fetched,
        "duration_seconds": round(duration, 2),
        "categories": categories_result,
    }


if __name__ == "__main__":
    snap = collect_snapshot(verbose=True)
    print(f"Snapshot ready: {snap['run_date']} with {len(snap['categories'])} categories.")
