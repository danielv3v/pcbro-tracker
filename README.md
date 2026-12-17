# PCbro Tracker

Daily listing trend tracker and private interactive analytics dashboard for **pcbro.ro**, automated with GitHub Actions and published via GitHub Pages with client-side AES-256-GCM encryption.

## What it tracks daily

- All **22 official `pcbro.ro` categories** discovered dynamically from `/sitemaps/categories.xml` (respects `robots.txt`; only fetches public sitemap and `/categorii/<slug>` pages).
- Full daily listing snapshots stored in SQLite (`data/pcbro.db.enc`, encrypted at rest):
  - Total active listings and per-category daily counts
  - Day-over-day churn: newly added listings, removed listings, net change, and price drops/increases
  - Median & average listing price (RON) and total active market value
  - Condition split (`Folosit` / `Nou` / `Defect/Piese`), HWiNFO verified count, warranty count, AI price ratings, and top Romanian counties

## Privacy model (key-locked GitHub Pages)

Even on a free **public** GitHub repository (required for GitHub Pages on GitHub Free):

1. **Zero plaintext data in Git**: `data/pcbro.db.enc` is zlib-compressed and encrypted with **AES-256-GCM** using a 256-bit key derived from `DASHBOARD_KEY` via **PBKDF2-HMAC-SHA256 (600,000 iterations)**. Plaintext `data/pcbro.db` is gitignored and deleted automatically after each run.
2. **Zero plaintext data on GitHub Pages**: `docs/data.enc.json` is AES-256-GCM ciphertext. `docs/index.html` contains only the static UI and decrypts `docs/data.enc.json` locally in your browser using the Web Crypto API (`crypto.subtle`).
3. **Optional bookmark URL**: You can bookmark `https://<user>.github.io/<repo>/#key=<your-key>` for one-click unlock. URL fragments (`#...`) are never sent to GitHub servers, and the page strips `#key=` from the address bar right after unlocking.

> **Note**: If you have GitHub Pro/Enterprise (private Pages) or deploy `/docs` on Cloudflare Pages with a private repo, you can make the repository private as well while keeping the encryption layer enabled.

## GitHub Actions + GitHub Pages setup

1. Create a GitHub repository and push this project to the `main` branch.
2. Add your encryption passphrase as a repository secret:
   - Go to **Settings -> Secrets and variables -> Actions -> New repository secret**
   - Name: `DASHBOARD_KEY`
   - Value: a strong passphrase you choose (save it in your password manager)
3. Enable GitHub Pages:
   - Go to **Settings -> Pages**
   - Source: **Deploy from a branch**
   - Branch: `main`, Folder: `/docs`, then **Save**
4. Trigger your first cloud run (or wait for the daily 06:00 UTC schedule):
   - Go to **Actions -> Daily PCbro Listing Snapshot -> Run workflow**
5. Open your GitHub Pages URL and unlock with `DASHBOARD_KEY`.

## Local usage

Double-click **`start.bat`** (Windows):

- Automatically reads `DASHBOARD_KEY` from your local gitignored `.env` file
- Installs missing Python packages if needed
- Collects today's `pcbro.ro` snapshot if today is not yet recorded (use `start.bat --force` to re-scrape today)
- Serves `docs/` locally and opens the decrypted dashboard in your browser

CLI commands:

```bash
pip install -r requirements.txt
```

Run a daily collection + encrypted build + local unencrypted preview (gitignored `local_dashboard.html`):

```powershell
$env:DASHBOARD_KEY = "your-strong-passphrase"
python scripts/run_daily.py --plain-out local_dashboard.html
```

Test the encrypted GitHub Pages bundle locally over HTTP:

```powershell
python -m http.server -d docs 8080
# Open http://localhost:8080 and enter your DASHBOARD_KEY
```

Rebuild the dashboard UI from the existing encrypted database without re-scraping:

```powershell
python scripts/run_daily.py --rebuild-only --plain-out local_dashboard.html
```

Run automated tests:

```powershell
python -m unittest discover -s tests -v
```
