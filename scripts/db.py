"""SQLite storage and analytics computation for daily pcbro.ro listing snapshots."""

from __future__ import annotations

import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

CATEGORY_GROUPS: dict[str, str] = {
    "placi-video": "PC Components",
    "procesoare": "PC Components",
    "placi-de-baza": "PC Components",
    "memorie-ram": "PC Components",
    "stocare": "PC Components",
    "surse-alimentare": "PC Components",
    "carcase": "PC Components",
    "coolere-racire": "PC Components",
    "sisteme-pc": "Systems & Laptops",
    "laptopuri": "Systems & Laptops",
    "monitoare": "Monitors & Peripherals",
    "tastaturi": "Monitors & Peripherals",
    "mouse-mousepad": "Monitors & Peripherals",
    "casti-audio": "Monitors & Peripherals",
    "periferice": "Monitors & Peripherals",
    "console-gaming": "Gaming & Mobile",
    "jocuri": "Gaming & Mobile",
    "telefoane": "Gaming & Mobile",
    "tablete": "Gaming & Mobile",
    "ceasuri": "Gaming & Mobile",
    "camere-video": "Gaming & Mobile",
    "servicii-it": "Services",
}

GROUP_ORDER = [
    "PC Components",
    "Systems & Laptops",
    "Monitors & Peripherals",
    "Gaming & Mobile",
    "Services",
    "Other",
]

SCHEMA_SQL = """
PRAGMA journal_mode = DELETE;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS runs (
    run_date TEXT PRIMARY KEY,
    collected_at_utc TEXT NOT NULL,
    total_listings INTEGER NOT NULL,
    reported_total INTEGER NOT NULL,
    category_count INTEGER NOT NULL,
    pages_fetched INTEGER NOT NULL,
    duration_seconds REAL NOT NULL,
    new_count INTEGER,
    removed_count INTEGER,
    net_change INTEGER,
    price_drops_count INTEGER,
    price_increases_count INTEGER,
    median_price_ron REAL,
    avg_price_ron REAL,
    total_value_ron REAL,
    verified_count INTEGER NOT NULL DEFAULT 0,
    warranty_count INTEGER NOT NULL DEFAULT 0,
    condition_used_count INTEGER NOT NULL DEFAULT 0,
    condition_new_count INTEGER NOT NULL DEFAULT 0,
    condition_other_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS categories (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    group_name TEXT NOT NULL,
    first_seen_date TEXT NOT NULL,
    last_seen_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_category_stats (
    run_date TEXT NOT NULL,
    category_slug TEXT NOT NULL,
    category_name TEXT NOT NULL,
    reported_count INTEGER NOT NULL,
    fetched_count INTEGER NOT NULL,
    new_count INTEGER,
    removed_count INTEGER,
    net_change INTEGER,
    median_price_ron REAL,
    avg_price_ron REAL,
    min_price_ron REAL,
    max_price_ron REAL,
    total_value_ron REAL,
    condition_used_count INTEGER NOT NULL DEFAULT 0,
    condition_new_count INTEGER NOT NULL DEFAULT 0,
    condition_other_count INTEGER NOT NULL DEFAULT 0,
    verified_count INTEGER NOT NULL DEFAULT 0,
    warranty_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (run_date, category_slug),
    FOREIGN KEY (run_date) REFERENCES runs(run_date) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS listings (
    listing_id TEXT PRIMARY KEY,
    category_slug TEXT NOT NULL,
    category_name TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    condition TEXT,
    location_city TEXT,
    location_county TEXT,
    is_verified INTEGER NOT NULL DEFAULT 0,
    has_warranty INTEGER NOT NULL DEFAULT 0,
    ai_price_verdict TEXT,
    listing_type TEXT,
    first_seen_date TEXT NOT NULL,
    last_seen_date TEXT NOT NULL,
    first_price_ron REAL,
    last_price_ron REAL,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS daily_listing_presence (
    run_date TEXT NOT NULL,
    listing_id TEXT NOT NULL,
    category_slug TEXT NOT NULL,
    price_ron REAL,
    PRIMARY KEY (run_date, listing_id, category_slug),
    FOREIGN KEY (run_date) REFERENCES runs(run_date) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_presence_date_cat
    ON daily_listing_presence(run_date, category_slug);

CREATE INDEX IF NOT EXISTS idx_presence_listing
    ON daily_listing_presence(listing_id, run_date);
"""


def get_category_group(slug: str) -> str:
    return CATEGORY_GROUPS.get(slug, "Other")


def connect_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


def _classify_condition(cond: str | None) -> str:
    if not cond:
        return "other"
    norm = cond.strip().lower()
    if norm in ("nou", "sigilat", "nou / sigilat", "resigilat"):
        return "new"
    if "folosit" in norm or "second" in norm or "utilizat" in norm:
        return "used"
    return "other"


def _valid_prices(items: list[dict[str, Any]]) -> list[float]:
    prices: list[float] = []
    for item in items:
        p = item.get("price")
        if isinstance(p, (int, float)) and p > 0:
            prices.append(float(p))
    return prices


def _price_summary(prices: list[float]) -> tuple[float | None, float | None, float | None, float | None, float]:
    if not prices:
        return None, None, None, None, 0.0
    return (
        round(statistics.median(prices), 2),
        round(sum(prices) / len(prices), 2),
        round(min(prices), 2),
        round(max(prices), 2),
        round(sum(prices), 2),
    )


def record_snapshot(conn: sqlite3.Connection, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Store one daily snapshot idempotently and compute diffs against the previous date."""
    run_date: str = snapshot["run_date"]
    collected_at_utc: str = snapshot["collected_at_utc"]
    pages_fetched: int = int(snapshot.get("pages_fetched", 0))
    duration_seconds: float = float(snapshot.get("duration_seconds", 0.0))
    categories_data: list[dict[str, Any]] = snapshot["categories"]

    prev_row = conn.execute(
        "SELECT run_date FROM runs WHERE run_date < ? ORDER BY run_date DESC LIMIT 1",
        (run_date,),
    ).fetchone()
    prev_date: str | None = prev_row["run_date"] if prev_row else None

    prev_all_ids: dict[str, float | None] = {}
    prev_by_cat: dict[str, set[str]] = defaultdict(set)
    if prev_date:
        for row in conn.execute(
            "SELECT listing_id, category_slug, price_ron FROM daily_listing_presence WHERE run_date = ?",
            (prev_date,),
        ):
            prev_all_ids[row["listing_id"]] = row["price_ron"]
            prev_by_cat[row["category_slug"]].add(row["listing_id"])

    # Deduplicate all unique listings across categories for site-wide totals
    unique_listings: dict[str, dict[str, Any]] = {}
    reported_total = 0
    for cat in categories_data:
        reported_total += int(cat["reported_count"])
        for item in cat["listings"]:
            lid = item["id"]
            if lid not in unique_listings:
                enriched = dict(item)
                enriched["_category_slug"] = cat["slug"]
                enriched["_category_name"] = cat["name"]
                unique_listings[lid] = enriched

    curr_all_ids = set(unique_listings.keys())
    if prev_date is not None:
        prev_id_set = set(prev_all_ids.keys())
        site_new = len(curr_all_ids - prev_id_set)
        site_removed = len(prev_id_set - curr_all_ids)
        site_net = site_new - site_removed
        price_drops = 0
        price_increases = 0
        for lid in curr_all_ids & prev_id_set:
            old_p = prev_all_ids.get(lid)
            new_p = unique_listings[lid].get("price")
            if isinstance(old_p, (int, float)) and isinstance(new_p, (int, float)) and old_p > 0 and new_p > 0:
                if new_p < old_p:
                    price_drops += 1
                elif new_p > old_p:
                    price_increases += 1
    else:
        site_new = None
        site_removed = None
        site_net = None
        price_drops = None
        price_increases = None

    all_items = list(unique_listings.values())
    all_prices = _valid_prices(all_items)
    site_med, site_avg, _, _, site_val = _price_summary(all_prices)
    site_verified = sum(1 for x in all_items if x.get("is_verified"))
    site_warranty = sum(1 for x in all_items if x.get("has_warranty"))
    site_used = sum(1 for x in all_items if _classify_condition(x.get("condition")) == "used")
    site_cond_new = sum(1 for x in all_items if _classify_condition(x.get("condition")) == "new")
    site_other = len(all_items) - site_used - site_cond_new

    with conn:
        # Make rerunning the same run_date cleanly idempotent
        conn.execute("DELETE FROM daily_listing_presence WHERE run_date = ?", (run_date,))
        conn.execute("DELETE FROM daily_category_stats WHERE run_date = ?", (run_date,))
        conn.execute("DELETE FROM runs WHERE run_date = ?", (run_date,))

        conn.execute(
            """
            INSERT INTO runs (
                run_date, collected_at_utc, total_listings, reported_total,
                category_count, pages_fetched, duration_seconds,
                new_count, removed_count, net_change,
                price_drops_count, price_increases_count,
                median_price_ron, avg_price_ron, total_value_ron,
                verified_count, warranty_count,
                condition_used_count, condition_new_count, condition_other_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_date,
                collected_at_utc,
                len(unique_listings),
                reported_total,
                len(categories_data),
                pages_fetched,
                round(duration_seconds, 2),
                site_new,
                site_removed,
                site_net,
                price_drops,
                price_increases,
                site_med,
                site_avg,
                site_val,
                site_verified,
                site_warranty,
                site_used,
                site_cond_new,
                site_other,
            ),
        )

        for cat in categories_data:
            slug = cat["slug"]
            name = cat["name"]
            group_name = get_category_group(slug)
            items = cat["listings"]
            reported_count = int(cat["reported_count"])

            conn.execute(
                """
                INSERT INTO categories (slug, name, group_name, first_seen_date, last_seen_date)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    name = excluded.name,
                    group_name = excluded.group_name,
                    last_seen_date = CASE
                        WHEN excluded.last_seen_date > categories.last_seen_date THEN excluded.last_seen_date
                        ELSE categories.last_seen_date
                    END
                """,
                (slug, name, group_name, run_date, run_date),
            )

            cat_ids = {item["id"] for item in items}
            if prev_date is not None:
                prev_cat_ids = prev_by_cat.get(slug, set())
                cat_new = len(cat_ids - prev_cat_ids)
                cat_removed = len(prev_cat_ids - cat_ids)
                cat_net = cat_new - cat_removed
            else:
                cat_new = None
                cat_removed = None
                cat_net = None

            prices = _valid_prices(items)
            c_med, c_avg, c_min, c_max, c_val = _price_summary(prices)
            c_used = sum(1 for x in items if _classify_condition(x.get("condition")) == "used")
            c_new = sum(1 for x in items if _classify_condition(x.get("condition")) == "new")
            c_other = len(items) - c_used - c_new
            c_ver = sum(1 for x in items if x.get("is_verified"))
            c_war = sum(1 for x in items if x.get("has_warranty"))

            conn.execute(
                """
                INSERT INTO daily_category_stats (
                    run_date, category_slug, category_name, reported_count, fetched_count,
                    new_count, removed_count, net_change,
                    median_price_ron, avg_price_ron, min_price_ron, max_price_ron, total_value_ron,
                    condition_used_count, condition_new_count, condition_other_count,
                    verified_count, warranty_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_date,
                    slug,
                    name,
                    reported_count,
                    len(items),
                    cat_new,
                    cat_removed,
                    cat_net,
                    c_med,
                    c_avg,
                    c_min,
                    c_max,
                    c_val,
                    c_used,
                    c_new,
                    c_other,
                    c_ver,
                    c_war,
                ),
            )

            presence_rows = [
                (
                    run_date,
                    item["id"],
                    slug,
                    float(item["price"]) if isinstance(item.get("price"), (int, float)) else None,
                )
                for item in items
            ]
            conn.executemany(
                """
                INSERT OR REPLACE INTO daily_listing_presence (run_date, listing_id, category_slug, price_ron)
                VALUES (?, ?, ?, ?)
                """,
                presence_rows,
            )

        # Upsert master listing catalog
        for lid, item in unique_listings.items():
            price = float(item["price"]) if isinstance(item.get("price"), (int, float)) else None
            conn.execute(
                """
                INSERT INTO listings (
                    listing_id, category_slug, category_name, title, url,
                    condition, location_city, location_county,
                    is_verified, has_warranty, ai_price_verdict, listing_type,
                    first_seen_date, last_seen_date, first_price_ron, last_price_ron, is_active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                ON CONFLICT(listing_id) DO UPDATE SET
                    category_slug = excluded.category_slug,
                    category_name = excluded.category_name,
                    title = excluded.title,
                    url = COALESCE(excluded.url, listings.url),
                    condition = excluded.condition,
                    location_city = excluded.location_city,
                    location_county = excluded.location_county,
                    is_verified = excluded.is_verified,
                    has_warranty = excluded.has_warranty,
                    ai_price_verdict = excluded.ai_price_verdict,
                    listing_type = excluded.listing_type,
                    last_seen_date = CASE
                        WHEN excluded.last_seen_date >= listings.last_seen_date THEN excluded.last_seen_date
                        ELSE listings.last_seen_date
                    END,
                    last_price_ron = CASE
                        WHEN excluded.last_seen_date >= listings.last_seen_date THEN excluded.last_price_ron
                        ELSE listings.last_price_ron
                    END
                """,
                (
                    lid,
                    item["_category_slug"],
                    item["_category_name"],
                    item.get("title") or "",
                    item.get("url"),
                    item.get("condition"),
                    item.get("location_city"),
                    item.get("location_county"),
                    1 if item.get("is_verified") else 0,
                    1 if item.get("has_warranty") else 0,
                    item.get("ai_price_verdict"),
                    item.get("listing_type"),
                    run_date,
                    run_date,
                    price,
                    price,
                ),
            )

        # Recompute active flag based on the latest stored run_date
        latest_date = conn.execute("SELECT MAX(run_date) AS d FROM runs").fetchone()["d"]
        conn.execute("UPDATE listings SET is_active = 0")
        if latest_date:
            conn.execute(
                """
                UPDATE listings SET is_active = 1
                WHERE listing_id IN (
                    SELECT DISTINCT listing_id FROM daily_listing_presence WHERE run_date = ?
                )
                """,
                (latest_date,),
            )

    return {
        "run_date": run_date,
        "total_listings": len(unique_listings),
        "reported_total": reported_total,
        "new_count": site_new,
        "removed_count": site_removed,
        "net_change": site_net,
        "price_drops_count": price_drops,
        "price_increases_count": price_increases,
        "median_price_ron": site_med,
    }


def export_dashboard_payload(conn: sqlite3.Connection) -> dict[str, Any]:
    """Build a compact, self-contained analytics payload for the web dashboard."""
    runs = [
        dict(r)
        for r in conn.execute("SELECT * FROM runs ORDER BY run_date ASC").fetchall()
    ]
    if not runs:
        return {"meta": {"days_tracked": 0}, "dates": [], "categories": [], "series": {}, "latest": None}

    dates = [r["run_date"] for r in runs]
    date_index = {d: i for i, d in enumerate(dates)}
    latest_run = runs[-1]
    latest_date = latest_run["run_date"]
    prev_date = dates[-2] if len(dates) >= 2 else None
    date_7d = dates[-8] if len(dates) >= 8 else (dates[0] if len(dates) >= 2 else None)

    cat_rows = [
        dict(r)
        for r in conn.execute("SELECT slug, name, group_name FROM categories").fetchall()
    ]
    cat_meta = {r["slug"]: r for r in cat_rows}

    # Fetch all daily_category_stats
    all_cat_stats = conn.execute(
        """
        SELECT * FROM daily_category_stats
        ORDER BY run_date ASC, category_slug ASC
        """
    ).fetchall()

    by_cat_series: dict[str, dict[str, list[Any]]] = {}
    latest_cat_map: dict[str, dict[str, Any]] = {}
    prev_cat_map: dict[str, dict[str, Any]] = {}
    cat_7d_map: dict[str, dict[str, Any]] = {}

    for slug in cat_meta:
        n = len(dates)
        by_cat_series[slug] = {
            "count": [0] * n,
            "reported_count": [0] * n,
            "median_price": [None] * n,
            "new_count": [None] * n,
            "removed_count": [None] * n,
            "net_change": [None] * n,
        }

    for row in all_cat_stats:
        r = dict(row)
        slug = r["category_slug"]
        if slug not in by_cat_series:
            n = len(dates)
            cat_meta[slug] = {
                "slug": slug,
                "name": r["category_name"],
                "group_name": get_category_group(slug),
            }
            by_cat_series[slug] = {
                "count": [0] * n,
                "reported_count": [0] * n,
                "median_price": [None] * n,
                "new_count": [None] * n,
                "removed_count": [None] * n,
                "net_change": [None] * n,
            }
        idx = date_index[r["run_date"]]
        by_cat_series[slug]["count"][idx] = r["fetched_count"]
        by_cat_series[slug]["reported_count"][idx] = r["reported_count"]
        by_cat_series[slug]["median_price"][idx] = r["median_price_ron"]
        by_cat_series[slug]["new_count"][idx] = r["new_count"]
        by_cat_series[slug]["removed_count"][idx] = r["removed_count"]
        by_cat_series[slug]["net_change"][idx] = r["net_change"]

        if r["run_date"] == latest_date:
            latest_cat_map[slug] = r
        if prev_date and r["run_date"] == prev_date:
            prev_cat_map[slug] = r
        if date_7d and r["run_date"] == date_7d:
            cat_7d_map[slug] = r

    # Order categories by latest active count descending
    ordered_slugs = sorted(
        cat_meta.keys(),
        key=lambda s: (latest_cat_map.get(s, {}).get("fetched_count", 0), cat_meta[s]["name"]),
        reverse=True,
    )

    total_active = latest_run["total_listings"] or 1
    latest_categories = []
    for slug in ordered_slugs:
        info = cat_meta[slug]
        cur = latest_cat_map.get(slug, {})
        prv = prev_cat_map.get(slug)
        w7 = cat_7d_map.get(slug)
        cnt = cur.get("fetched_count", 0)
        delta_1d = (cnt - prv["fetched_count"]) if prv is not None else None
        delta_7d = (cnt - w7["fetched_count"]) if w7 is not None else None
        latest_categories.append(
            {
                "slug": slug,
                "name": info["name"],
                "group": info["group_name"],
                "url": f"https://pcbro.ro/categorii/{slug}",
                "count": cnt,
                "reported_count": cur.get("reported_count", 0),
                "share_pct": round((cnt / total_active) * 100.0, 2),
                "delta_1d": delta_1d,
                "delta_7d": delta_7d,
                "new_count": cur.get("new_count"),
                "removed_count": cur.get("removed_count"),
                "net_change": cur.get("net_change"),
                "median_price": cur.get("median_price_ron"),
                "avg_price": cur.get("avg_price_ron"),
                "min_price": cur.get("min_price_ron"),
                "max_price": cur.get("max_price_ron"),
                "total_value": cur.get("total_value_ron", 0.0),
                "used_count": cur.get("condition_used_count", 0),
                "new_cond_count": cur.get("condition_new_count", 0),
                "other_cond_count": cur.get("condition_other_count", 0),
                "verified_count": cur.get("verified_count", 0),
                "warranty_count": cur.get("warranty_count", 0),
                "sparkline": by_cat_series[slug]["count"][-14:],
            }
        )

    # Active listing breakdowns (conditions, counties, price verdicts)
    active_rows = conn.execute(
        """
        SELECT l.listing_id, l.title, l.category_slug, l.category_name, l.url,
               l.condition, l.location_county, l.location_city, l.is_verified,
               l.has_warranty, l.ai_price_verdict, l.first_seen_date, l.last_price_ron
        FROM listings l
        WHERE l.listing_id IN (
            SELECT DISTINCT listing_id FROM daily_listing_presence WHERE run_date = ?
        )
        """,
        (latest_date,),
    ).fetchall()

    cond_counter: Counter[str] = Counter()
    county_counter: Counter[str] = Counter()
    verdict_counter: Counter[str] = Counter()
    for row in active_rows:
        cond_counter[row["condition"] or "Necunoscut"] += 1
        county_counter[row["location_county"] or "Necunoscut"] += 1
        verdict_counter[row["ai_price_verdict"] or "unrated"] += 1

    # Movers (added, removed, price changes vs previous date)
    added_movers: list[dict[str, Any]] = []
    removed_movers: list[dict[str, Any]] = []
    price_change_movers: list[dict[str, Any]] = []

    if prev_date:
        cur_presence = {
            r["listing_id"]: r["price_ron"]
            for r in conn.execute(
                "SELECT listing_id, MIN(price_ron) AS price_ron FROM daily_listing_presence WHERE run_date = ? GROUP BY listing_id",
                (latest_date,),
            )
        }
        prev_presence = {
            r["listing_id"]: r["price_ron"]
            for r in conn.execute(
                "SELECT listing_id, MIN(price_ron) AS price_ron FROM daily_listing_presence WHERE run_date = ? GROUP BY listing_id",
                (prev_date,),
            )
        }
        added_ids = set(cur_presence.keys()) - set(prev_presence.keys())
        removed_ids = set(prev_presence.keys()) - set(cur_presence.keys())
        common_ids = set(cur_presence.keys()) & set(prev_presence.keys())

        if added_ids:
            placeholders = ",".join("?" for _ in added_ids)
            for r in conn.execute(
                f"""
                SELECT listing_id, title, category_name, category_slug, url, last_price_ron,
                       condition, location_county, is_verified
                FROM listings
                WHERE listing_id IN ({placeholders})
                ORDER BY COALESCE(last_price_ron, 0) DESC
                LIMIT 60
                """,
                list(added_ids),
            ):
                added_movers.append(
                    {
                        "id": r["listing_id"],
                        "title": r["title"],
                        "category": r["category_name"],
                        "category_slug": r["category_slug"],
                        "url": r["url"] or f"https://pcbro.ro/categorii/{r['category_slug']}",
                        "price": r["last_price_ron"],
                        "condition": r["condition"],
                        "county": r["location_county"],
                        "verified": bool(r["is_verified"]),
                    }
                )

        if removed_ids:
            placeholders = ",".join("?" for _ in removed_ids)
            for r in conn.execute(
                f"""
                SELECT listing_id, title, category_name, category_slug, url, last_price_ron,
                       condition, location_county, first_seen_date, last_seen_date
                FROM listings
                WHERE listing_id IN ({placeholders})
                ORDER BY COALESCE(last_price_ron, 0) DESC
                LIMIT 60
                """,
                list(removed_ids),
            ):
                removed_movers.append(
                    {
                        "id": r["listing_id"],
                        "title": r["title"],
                        "category": r["category_name"],
                        "category_slug": r["category_slug"],
                        "url": r["url"] or f"https://pcbro.ro/categorii/{r['category_slug']}",
                        "price": r["last_price_ron"],
                        "condition": r["condition"],
                        "county": r["location_county"],
                        "first_seen": r["first_seen_date"],
                        "last_seen": r["last_seen_date"],
                    }
                )

        changed_ids = []
        for lid in common_ids:
            old_p = prev_presence.get(lid)
            new_p = cur_presence.get(lid)
            if isinstance(old_p, (int, float)) and isinstance(new_p, (int, float)) and old_p > 0 and new_p > 0 and old_p != new_p:
                changed_ids.append((lid, old_p, new_p, round(new_p - old_p, 2), round(((new_p - old_p) / old_p) * 100.0, 1)))
        changed_ids.sort(key=lambda x: abs(x[3]), reverse=True)
        top_changed = changed_ids[:60]
        if top_changed:
            id_list = [x[0] for x in top_changed]
            change_lookup = {x[0]: x for x in top_changed}
            placeholders = ",".join("?" for _ in id_list)
            rows_map = {
                r["listing_id"]: r
                for r in conn.execute(
                    f"""
                    SELECT listing_id, title, category_name, category_slug, url, condition, location_county
                    FROM listings WHERE listing_id IN ({placeholders})
                    """,
                    id_list,
                )
            }
            for lid, old_p, new_p, delta, pct in top_changed:
                r = rows_map.get(lid)
                if not r:
                    continue
                price_change_movers.append(
                    {
                        "id": lid,
                        "title": r["title"],
                        "category": r["category_name"],
                        "category_slug": r["category_slug"],
                        "url": r["url"] or f"https://pcbro.ro/categorii/{r['category_slug']}",
                        "old_price": old_p,
                        "new_price": new_p,
                        "delta": delta,
                        "pct": pct,
                        "county": r["location_county"],
                    }
                )

    total_ever_seen = conn.execute("SELECT COUNT(*) AS c FROM listings").fetchone()["c"]
    prev_run = runs[-2] if len(runs) >= 2 else None
    delta_total_1d = (
        latest_run["total_listings"] - prev_run["total_listings"]
        if prev_run is not None
        else None
    )
    delta_total_pct = (
        round((delta_total_1d / prev_run["total_listings"]) * 100.0, 2)
        if prev_run is not None and prev_run["total_listings"] > 0 and delta_total_1d is not None
        else None
    )

    return {
        "meta": {
            "source": "pcbro.ro",
            "latest_date": latest_date,
            "collected_at_utc": latest_run["collected_at_utc"],
            "days_tracked": len(runs),
            "category_count": len(ordered_slugs),
            "total_unique_ever_seen": total_ever_seen,
            "pages_fetched_latest": latest_run["pages_fetched"],
            "duration_seconds_latest": latest_run["duration_seconds"],
            "groups": [g for g in GROUP_ORDER if any(cat_meta[s]["group_name"] == g for s in ordered_slugs)],
        },
        "dates": dates,
        "categories": [
            {
                "slug": s,
                "name": cat_meta[s]["name"],
                "group": cat_meta[s]["group_name"],
            }
            for s in ordered_slugs
        ],
        "series": {
            "total": [r["total_listings"] for r in runs],
            "reported_total": [r["reported_total"] for r in runs],
            "new_count": [r["new_count"] for r in runs],
            "removed_count": [r["removed_count"] for r in runs],
            "net_change": [r["net_change"] for r in runs],
            "price_drops": [r["price_drops_count"] for r in runs],
            "price_increases": [r["price_increases_count"] for r in runs],
            "median_price": [r["median_price_ron"] for r in runs],
            "avg_price": [r["avg_price_ron"] for r in runs],
            "total_value": [r["total_value_ron"] for r in runs],
            "verified_count": [r["verified_count"] for r in runs],
            "warranty_count": [r["warranty_count"] for r in runs],
            "used_count": [r["condition_used_count"] for r in runs],
            "new_cond_count": [r["condition_new_count"] for r in runs],
            "by_category": {s: by_cat_series[s] for s in ordered_slugs},
        },
        "latest": {
            "run_date": latest_date,
            "prev_date": prev_date,
            "total_listings": latest_run["total_listings"],
            "reported_total": latest_run["reported_total"],
            "delta_1d": delta_total_1d,
            "delta_1d_pct": delta_total_pct,
            "new_count": latest_run["new_count"],
            "removed_count": latest_run["removed_count"],
            "net_change": latest_run["net_change"],
            "price_drops_count": latest_run["price_drops_count"],
            "price_increases_count": latest_run["price_increases_count"],
            "median_price": latest_run["median_price_ron"],
            "avg_price": latest_run["avg_price_ron"],
            "total_value": latest_run["total_value_ron"],
            "verified_count": latest_run["verified_count"],
            "verified_pct": round((latest_run["verified_count"] / total_active) * 100.0, 2),
            "warranty_count": latest_run["warranty_count"],
            "warranty_pct": round((latest_run["warranty_count"] / total_active) * 100.0, 2),
            "used_count": latest_run["condition_used_count"],
            "new_cond_count": latest_run["condition_new_count"],
            "other_cond_count": latest_run["condition_other_count"],
            "categories": latest_categories,
            "conditions": [{"label": k, "count": v} for k, v in cond_counter.most_common()],
            "counties": [{"label": k, "count": v} for k, v in county_counter.most_common(12)],
            "price_verdicts": [{"label": k, "count": v} for k, v in verdict_counter.most_common()],
            "movers": {
                "added": added_movers,
                "removed": removed_movers,
                "price_changes": price_change_movers,
            },
        },
    }
