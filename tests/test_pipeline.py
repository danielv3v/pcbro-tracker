"""Automated tests for crypto interop, RSC parser, SQLite churn stats, and encrypted dashboard build."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from build_dashboard import build_dashboards
from collector import parse_category_page
from crypto_util import decrypt_bytes, encrypt_bytes
from db import connect_db, export_dashboard_payload, record_snapshot


class TestPCbroPipeline(unittest.TestCase):
    def test_crypto_roundtrip_and_wrong_key(self) -> None:
        secret = "correct-horse-battery-staple-2026"
        sample = {"hello": "Plăci Video (GPU)", "count": 79}
        raw = json.dumps(sample, ensure_ascii=False).encode("utf-8")
        env = encrypt_bytes(raw, secret, compress=False, iterations=10_000)

        self.assertEqual(env["alg"], "AES-256-GCM")
        self.assertNotIn("Plăci Video", json.dumps(env))
        self.assertEqual(json.loads(decrypt_bytes(env, secret).decode("utf-8")), sample)

        with self.assertRaises(Exception):
            decrypt_bytes(env, "wrong-key")

    def test_python_to_webcrypto_node_interop(self) -> None:
        """Verify Browser Web Crypto API (tested via Node crypto.subtle) decrypts Python output."""
        secret = "test-passphrase-pcbro!@#"
        sample = {"ok": True, "ro": "Plăci de Bază & Căști", "n": 1392}
        raw = json.dumps(sample, ensure_ascii=False).encode("utf-8")
        env = encrypt_bytes(raw, secret, compress=False, iterations=20_000)

        js = r"""
const env = JSON.parse(process.argv[1]);
const pass = process.argv[2];
(async () => {
  const salt = Buffer.from(env.salt, 'base64');
  const iv = Buffer.from(env.iv, 'base64');
  const ct = Buffer.from(env.ct, 'base64');
  const keyMat = await crypto.subtle.importKey('raw', new TextEncoder().encode(pass), 'PBKDF2', false, ['deriveKey']);
  const aesKey = await crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt, iterations: env.iterations, hash: 'SHA-256' },
    keyMat,
    { name: 'AES-GCM', length: 256 },
    false,
    ['decrypt']
  );
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv }, aesKey, ct);
  process.stdout.write(new TextDecoder().decode(plain));
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(
            ["node", "-e", js, json.dumps(env), secret],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(json.loads(proc.stdout), sample)

    def test_rsc_parser_handles_split_chunks_and_quotes(self) -> None:
        # Simulate Next.js splitting a JSON object across two self.__next_f.push chunks
        chunk_a = (
            '{"basePath":"/categorii/placi-video","initialCategory":"Plăci Video (GPU)"}'
            '{"count":2,"page":1,"totalPages":1}'
            '{"id":"11111111-1111-1111-1111-111111111111","title":"RTX 4070 \\"Super\\" 12GB","price":2600,"condition":"Folo'
        )
        chunk_b = (
            'sit","category":"Plăci Video (GPU)","is_verified":true,"location_city":"Bucuresti",'
            '"location_county":"Bucuresti","has_warranty":true,"ai_price_verdict":"good","listing_type":"sell"}'
        )
        html = (
            '<a href="/anunt/rtx-4070-super-11111111-1111-1111-1111-111111111111">link</a>'
            f'<script>self.__next_f.push([1,{json.dumps(chunk_a)}])</script>'
            f'<script>self.__next_f.push([1,{json.dumps(chunk_b)}])</script>'
        )
        parsed = parse_category_page(html, "placi-video")
        self.assertEqual(parsed["name"], "Plăci Video (GPU)")
        self.assertEqual(parsed["reported_count"], 2)
        self.assertEqual(len(parsed["listings"]), 1)
        item = parsed["listings"][0]
        self.assertEqual(item["title"], 'RTX 4070 "Super" 12GB')
        self.assertEqual(item["condition"], "Folosit")
        self.assertTrue(item["is_verified"])
        self.assertEqual(
            item["url"],
            "https://pcbro.ro/anunt/rtx-4070-super-11111111-1111-1111-1111-111111111111",
        )

    def test_multiday_db_churn_and_encrypted_dashboard_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "test.db"
            docs_dir = tmp_dir / "docs"
            conn = connect_db(db_path)

            day1 = {
                "run_date": "2026-12-16",
                "collected_at_utc": "2026-12-16T06:00:00Z",
                "pages_fetched": 2,
                "duration_seconds": 1.2,
                "categories": [
                    {
                        "slug": "placi-video",
                        "name": "Plăci Video (GPU)",
                        "reported_count": 2,
                        "listings": [
                            {"id": "a1", "title": "RTX 4060", "price": 1500, "condition": "Folosit", "is_verified": True, "has_warranty": False, "location_county": "Cluj", "ai_price_verdict": "good"},
                            {"id": "a2", "title": "RX 6700 XT", "price": 1200, "condition": "Folosit", "is_verified": False, "has_warranty": False, "location_county": "Bucuresti", "ai_price_verdict": "fair"},
                        ],
                    }
                ],
            }
            s1 = record_snapshot(conn, day1)
            self.assertEqual(s1["total_listings"], 2)
            self.assertIsNone(s1["new_count"])

            # Day 2: a2 removed, a1 price dropped 1500 -> 1350, a3 added
            day2 = {
                "run_date": "2026-12-17",
                "collected_at_utc": "2026-12-17T06:00:00Z",
                "pages_fetched": 2,
                "duration_seconds": 1.1,
                "categories": [
                    {
                        "slug": "placi-video",
                        "name": "Plăci Video (GPU)",
                        "reported_count": 2,
                        "listings": [
                            {"id": "a1", "title": "RTX 4060", "price": 1350, "condition": "Folosit", "is_verified": True, "has_warranty": False, "location_county": "Cluj", "ai_price_verdict": "good"},
                            {"id": "a3", "title": "RTX 5080 New", "price": 5500, "condition": "Nou", "is_verified": False, "has_warranty": True, "location_county": "Timis", "ai_price_verdict": "high"},
                        ],
                    }
                ],
            }
            s2 = record_snapshot(conn, day2)
            self.assertEqual(s2["new_count"], 1)
            self.assertEqual(s2["removed_count"], 1)
            self.assertEqual(s2["net_change"], 0)
            self.assertEqual(s2["price_drops_count"], 1)

            # Re-running day 2 must be idempotent
            s2_repeat = record_snapshot(conn, day2)
            self.assertEqual(s2_repeat["new_count"], 1)
            self.assertEqual(s2_repeat["removed_count"], 1)

            payload = export_dashboard_payload(conn)
            conn.close()
            self.assertEqual(payload["meta"]["days_tracked"], 2)
            self.assertEqual(len(payload["latest"]["movers"]["added"]), 1)
            self.assertEqual(len(payload["latest"]["movers"]["removed"]), 1)
            self.assertEqual(len(payload["latest"]["movers"]["price_changes"]), 1)
            self.assertEqual(payload["latest"]["movers"]["price_changes"][0]["delta"], -150.0)

            # Build encrypted docs/ and verify ZERO plaintext listing titles leak
            build_dashboards(db_path, docs_dir=docs_dir, passphrase="my-secret-key", inline_encrypted_fallback=False)
            index_html = (docs_dir / "index.html").read_text(encoding="utf-8")
            enc_json = (docs_dir / "data.enc.json").read_text(encoding="utf-8")
            self.assertNotIn("RTX 5080 New", index_html)
            self.assertNotIn("RTX 5080 New", enc_json)
            self.assertIn("AES-256-GCM", enc_json)


if __name__ == "__main__":
    unittest.main()
