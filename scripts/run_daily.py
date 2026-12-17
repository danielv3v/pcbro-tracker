"""End-to-end daily snapshot runner for PCbro Tracker.

Flow:
1. Decrypt data/pcbro.db.enc -> data/pcbro.db (if encrypted DB exists).
2. Collect today's listings across all pcbro.ro categories and record in SQLite.
3. Build encrypted GitHub Pages bundle in docs/ (index.html + data.enc.json).
4. Re-encrypt data/pcbro.db -> data/pcbro.db.enc atomically.
5. Delete plaintext data/pcbro.db (unless --keep-plain-db is passed).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from build_dashboard import build_dashboards
from collector import collect_snapshot
from crypto_util import decrypt_file, encrypt_file
from db import connect_db, record_snapshot

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "pcbro.db"
DEFAULT_ENC_DB = ROOT / "data" / "pcbro.db.enc"
DEFAULT_DOCS = ROOT / "docs"


def run_pipeline(
    *,
    passphrase: str | None,
    db_path: Path = DEFAULT_DB,
    enc_db_path: Path = DEFAULT_ENC_DB,
    docs_dir: Path = DEFAULT_DOCS,
    plain_dashboard: Path | None = None,
    rebuild_only: bool = False,
    keep_plain_db: bool = False,
    delay_seconds: float = 0.2,
    inline_encrypted_fallback: bool = False,
) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    created_temp_db = False

    if enc_db_path.exists():
        if not passphrase:
            raise RuntimeError(
                f"{enc_db_path} exists, so DASHBOARD_KEY (or --key) is required to decrypt it."
            )
        print(f"[crypto] Decrypting {enc_db_path.name}...")
        decrypt_file(enc_db_path, db_path, passphrase)
        created_temp_db = True
    elif not db_path.exists() and rebuild_only:
        raise RuntimeError("No existing database found for --rebuild-only.")

    try:
        summary: dict = {}
        if not rebuild_only:
            snapshot = collect_snapshot(delay_seconds=delay_seconds, verbose=True)
            conn = connect_db(db_path)
            try:
                summary = record_snapshot(conn, snapshot)
            finally:
                conn.close()
            print(
                f"[db] Recorded {summary['run_date']}: total={summary['total_listings']} "
                f"(reported={summary['reported_total']}, new={summary['new_count']}, "
                f"removed={summary['removed_count']}, median={summary['median_price_ron']} RON)"
            )

        payload = build_dashboards(
            db_path,
            docs_dir=docs_dir,
            passphrase=passphrase,
            plain_output=plain_dashboard,
            inline_encrypted_fallback=inline_encrypted_fallback,
        )
        meta = payload.get("meta", {})
        print(
            f"[dashboard] Generated docs for {meta.get('latest_date')} "
            f"({meta.get('days_tracked')} day(s), {meta.get('category_count')} categories)"
        )

        if passphrase:
            tmp_enc = enc_db_path.with_suffix(".enc.tmp")
            encrypt_file(db_path, tmp_enc, passphrase, compress=True)
            os.replace(tmp_enc, enc_db_path)
            size_kb = enc_db_path.stat().st_size / 1024.0
            print(f"[crypto] Saved encrypted database to {enc_db_path.name} ({size_kb:.1f} KB)")

        return {"summary": summary, "meta": meta}
    finally:
        if passphrase and not keep_plain_db and db_path.exists():
            # Always clean up plaintext DB when encryption is active unless explicitly kept
            if created_temp_db or enc_db_path.exists():
                db_path.unlink(missing_ok=True)
                for sidecar in ("-journal", "-wal", "-shm"):
                    Path(str(db_path) + sidecar).unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily pcbro.ro listing collection and encrypted dashboard build.")
    parser.add_argument(
        "--key",
        default=os.environ.get("DASHBOARD_KEY", ""),
        help="Encryption passphrase (defaults to DASHBOARD_KEY environment variable)",
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Local plaintext SQLite path")
    parser.add_argument("--enc-db", type=Path, default=DEFAULT_ENC_DB, help="Encrypted SQLite path")
    parser.add_argument("--docs-dir", type=Path, default=DEFAULT_DOCS, help="GitHub Pages output dir")
    parser.add_argument(
        "--plain-out",
        type=Path,
        default=None,
        help="Optional gitignored local HTML preview (e.g. local_dashboard.html)",
    )
    parser.add_argument(
        "--rebuild-only",
        action="store_true",
        help="Rebuild dashboard from existing DB without fetching pcbro.ro",
    )
    parser.add_argument(
        "--keep-plain-db",
        action="store_true",
        help="Keep unencrypted local data/pcbro.db after encrypting (gitignored)",
    )
    parser.add_argument(
        "--inline-fallback",
        action="store_true",
        help="Also inline encrypted envelope into docs/index.html for offline file:// opening",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Polite delay in seconds between HTTP requests (default: 0.2)",
    )
    args = parser.parse_args()

    key = args.key.strip() or None
    if not key and args.plain_out is None:
        print(
            "ERROR: Set DASHBOARD_KEY environment variable or pass --key (or --plain-out for local-only preview).",
            file=sys.stderr,
        )
        raise SystemExit(1)

    run_pipeline(
        passphrase=key,
        db_path=args.db,
        enc_db_path=args.enc_db,
        docs_dir=args.docs_dir,
        plain_dashboard=args.plain_out,
        rebuild_only=args.rebuild_only,
        keep_plain_db=args.keep_plain_db,
        delay_seconds=args.delay,
        inline_encrypted_fallback=args.inline_fallback,
    )


if __name__ == "__main__":
    main()
