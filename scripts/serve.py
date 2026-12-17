"""One-command launcher for PCbro Tracker (used by start.bat).

Loads DASHBOARD_KEY from .env (or env var), runs today's snapshot automatically
if not yet collected for today's Romania date (or when --force is passed),
serves docs/ on localhost, and opens the dashboard in the default browser.
"""

from __future__ import annotations

import argparse
import functools
import getpass
import http.server
import os
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import webbrowser
from pathlib import Path

from collector import bucharest_today_iso
from crypto_util import decrypt_file
from db import connect_db
from run_daily import DEFAULT_DB, DEFAULT_DOCS, DEFAULT_ENC_DB, run_pipeline

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def get_passphrase() -> str:
    load_dotenv(ENV_FILE)
    key = os.environ.get("DASHBOARD_KEY", "").strip()
    if key:
        return key
    print("DASHBOARD_KEY not found in .env or environment.")
    key = getpass.getpass("Enter dashboard access key: ").strip()
    if not key:
        raise SystemExit("Aborted: empty access key.")
    return key


def latest_recorded_date(enc_db_path: Path, passphrase: str) -> str | None:
    if not enc_db_path.exists():
        return None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "check.db"
        decrypt_file(enc_db_path, tmp_db, passphrase)
        conn = connect_db(tmp_db)
        try:
            row = conn.execute("SELECT MAX(run_date) AS d FROM runs").fetchone()
            return row["d"] if row else None
        finally:
            conn.close()


def pick_port(preferred: int) -> int:
    for port in [preferred, preferred + 1, preferred + 2, 0]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 0


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


def sync_git_if_clean() -> None:
    if not (ROOT / ".git").exists():
        return
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if status.returncode == 0 and not status.stdout.strip():
            pull = subprocess.run(
                ["git", "pull", "--ff-only"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=20,
            )
            if pull.returncode == 0 and "Already up to date" not in pull.stdout:
                print("[git] Pulled latest daily snapshots from GitHub.")
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect daily pcbro.ro snapshot (if needed) and open dashboard.")
    parser.add_argument("--force", action="store_true", help="Force re-scraping pcbro.ro even if today is already saved")
    parser.add_argument("--skip-collect", action="store_true", help="Skip scraping and immediately open dashboard")
    parser.add_argument("--port", type=int, default=8080, help="Local HTTP port (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Start server without launching browser")
    parser.add_argument("--no-serve", action="store_true", help="Run collection/build only and exit")
    args = parser.parse_args()

    sync_git_if_clean()
    passphrase = get_passphrase()
    today = bucharest_today_iso()
    enc_ready = DEFAULT_ENC_DB.exists() and (DEFAULT_DOCS / "data.enc.json").exists() and (DEFAULT_DOCS / "index.html").exists()

    need_collect = args.force or (not enc_ready and not args.skip_collect)
    if not need_collect and not args.skip_collect:
        latest = latest_recorded_date(DEFAULT_ENC_DB, passphrase)
        if latest != today:
            need_collect = True
            print(f"[sync] Latest snapshot is {latest or 'none'}; collecting today ({today})...")
        else:
            print(f"[sync] Today's snapshot ({today}) is already up to date. (Use start.bat --force to re-scrape)")

    if need_collect:
        run_pipeline(
            passphrase=passphrase,
            db_path=DEFAULT_DB,
            enc_db_path=DEFAULT_ENC_DB,
            docs_dir=DEFAULT_DOCS,
            rebuild_only=False,
            keep_plain_db=False,
        )
    elif not enc_ready:
        run_pipeline(
            passphrase=passphrase,
            db_path=DEFAULT_DB,
            enc_db_path=DEFAULT_ENC_DB,
            docs_dir=DEFAULT_DOCS,
            rebuild_only=True,
            keep_plain_db=False,
        )

    if args.no_serve:
        return

    port = pick_port(args.port)
    handler = functools.partial(QuietHandler, directory=str(DEFAULT_DOCS))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    base_url = f"http://127.0.0.1:{port}/"
    unlock_url = f"{base_url}#key={urllib.parse.quote(passphrase, safe='')}"

    print("")
    print("============================================================")
    print("  PCbro Tracker is running")
    print(f"  Dashboard URL: {base_url}")
    print("  Encryption:    AES-256-GCM (auto-decrypted via local .env)")
    print("  Press Ctrl+C in this window to stop.")
    print("============================================================")
    print("")

    if not args.no_browser:
        threading.Timer(0.3, lambda: webbrowser.open(unlock_url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[stop] Server stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
