"""Generate the standalone interactive HTML dashboard from SQLite analytics."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

from crypto_util import encrypt_bytes
from db import connect_db, export_dashboard_payload

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = ROOT / "scripts" / "dashboard_template.html"
ICONS_DIR = ROOT / "design" / "assets" / "icons"
MARK_PATH = ROOT / "design" / "assets" / "mark.svg"


def _load_svg(path: Path) -> str:
    raw = path.read_text(encoding="utf-8").strip()
    # Strip XML declaration and normalize Carbon 48x48 intrinsic attributes to 16x16
    raw = re.sub(r"<\?xml[^?]*\?>\s*", "", raw)
    raw = re.sub(r'\bwidth="48"\s+height="48"', 'width="16" height="16"', raw)
    return raw


def _inject_assets(html: str) -> str:
    mark_svg = _load_svg(MARK_PATH)
    html = html.replace("{{BRAND_MARK}}", mark_svg)

    def repl_inline(match: re.Match[str]) -> str:
        name = match.group(1)
        icon_file = ICONS_DIR / f"{name}.svg"
        if not icon_file.exists():
            raise FileNotFoundError(f"Missing SVG icon: {icon_file}")
        return _load_svg(icon_file)

    html = re.sub(r"\{\{ICON_([a-z0-9-]+)\}\}", repl_inline, html)

    def repl_json(match: re.Match[str]) -> str:
        name = match.group(1)
        icon_file = ICONS_DIR / f"{name}.svg"
        if not icon_file.exists():
            raise FileNotFoundError(f"Missing SVG icon: {icon_file}")
        return json.dumps(_load_svg(icon_file))

    html = re.sub(r"__ICON_JSON_([a-z0-9-]+)__", repl_json, html)
    return html


def render_dashboard_html(
    *,
    plain_payload: dict[str, Any] | None = None,
    encrypted_envelope: dict[str, Any] | None = None,
) -> str:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    html = _inject_assets(template)
    plain_js = json.dumps(plain_payload, ensure_ascii=False, separators=(",", ":")) if plain_payload is not None else "null"
    env_js = json.dumps(encrypted_envelope, ensure_ascii=False, separators=(",", ":")) if encrypted_envelope is not None else "null"
    # Prevent closing script tags in untrusted listing titles
    plain_js = plain_js.replace("</", "<\\/")
    env_js = env_js.replace("</", "<\\/")
    html = html.replace("__PLAIN_PAYLOAD_JSON__", plain_js)
    html = html.replace("__ENCRYPTED_ENVELOPE_JSON__", env_js)
    return html


def build_dashboards(
    db_path: Path,
    *,
    docs_dir: Path,
    passphrase: str | None = None,
    plain_output: Path | None = None,
    inline_encrypted_fallback: bool = True,
) -> dict[str, Any]:
    conn = connect_db(db_path)
    try:
        payload = export_dashboard_payload(conn)
    finally:
        conn.close()

    docs_dir.mkdir(parents=True, exist_ok=True)
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")

    if passphrase:
        raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        envelope = encrypt_bytes(raw_json, passphrase, compress=False)
        data_enc_path = docs_dir / "data.enc.json"
        data_enc_path.write_text(json.dumps(envelope, separators=(",", ":")), encoding="utf-8")

        html = render_dashboard_html(
            plain_payload=None,
            encrypted_envelope=envelope if inline_encrypted_fallback else None,
        )
        (docs_dir / "index.html").write_text(html, encoding="utf-8")

    if plain_output is not None:
        plain_output.parent.mkdir(parents=True, exist_ok=True)
        plain_html = render_dashboard_html(plain_payload=payload, encrypted_envelope=None)
        plain_output.write_text(plain_html, encoding="utf-8")

    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Build PCbro Tracker dashboard HTML & encrypted data.")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "pcbro.db", help="Path to SQLite database")
    parser.add_argument("--docs-dir", type=Path, default=ROOT / "docs", help="Output directory for GitHub Pages")
    parser.add_argument(
        "--key",
        default=os.environ.get("DASHBOARD_KEY", ""),
        help="Encryption passphrase (defaults to DASHBOARD_KEY env var)",
    )
    parser.add_argument(
        "--plain-out",
        type=Path,
        default=None,
        help="Optional gitignored local unencrypted HTML output (e.g. local_dashboard.html)",
    )
    args = parser.parse_args()

    if not args.key and args.plain_out is None:
        raise SystemExit("Provide --key / DASHBOARD_KEY for encrypted docs/ build, or --plain-out for local preview.")

    payload = build_dashboards(
        args.db,
        docs_dir=args.docs_dir,
        passphrase=args.key or None,
        plain_output=args.plain_out,
    )
    meta = payload.get("meta", {})
    print(
        f"[dashboard] Built for {meta.get('latest_date')} "
        f"({meta.get('days_tracked')} days, {meta.get('category_count')} categories)"
    )


if __name__ == "__main__":
    main()
