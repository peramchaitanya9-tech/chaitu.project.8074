"""Automated tests for Chaitu Vault backend API and storage."""

from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from server import create_server


class ChaituVaultServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.storage_dir = Path(self.tmp_dir.name) / "storage"
        self.server, self.store = create_server(
            host="127.0.0.1", port=0, storage_dir=self.storage_dir
        )
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp_dir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers=headers or {},
            method=method,
        )
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    def test_static_homepage_serves_html(self) -> None:
        status, headers, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn(b"Chaitu Vault", body)

    def test_image_upload_list_view_redownload_zip_and_delete(self) -> None:
        # 1x1 valid PNG bytes
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc```\xf8\x0f"
            b"\x00\x01\x04\x01\x00\x18\xdd\x8d\xb1\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        status, _, body = self._request(
            "POST",
            "/api/images",
            body=png_bytes,
            headers={
                "Content-Type": "image/png",
                "X-File-Name": urllib.parse.quote("important_id.png"),
                "X-Title": urllib.parse.quote("My Important ID"),
                "X-Category": urllib.parse.quote("Documents"),
                "X-Notes": urllib.parse.quote("Keep safe"),
            },
        )
        self.assertEqual(status, 201)
        created = json.loads(body.decode("utf-8"))["image"]
        image_id = created["id"]
        self.assertEqual(created["title"], "My Important ID")
        self.assertEqual(created["category"], "Documents")
        self.assertEqual(created["size_bytes"], len(png_bytes))

        # List & search
        status, _, list_body = self._request("GET", "/api/images?q=Important")
        self.assertEqual(status, 200)
        images = json.loads(list_body.decode("utf-8"))["images"]
        self.assertEqual(len(images), 1)

        # Redownload original image
        status, headers, dl_bytes = self._request("GET", f"/api/images/{image_id}/download")
        self.assertEqual(status, 200)
        self.assertIn("attachment;", headers.get("Content-Disposition", ""))
        self.assertEqual(dl_bytes, png_bytes)

        # Redownload all as ZIP
        status, headers, zip_bytes = self._request("GET", "/api/images/download-all")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            self.assertEqual(zf.namelist(), ["important_id.png"])
            self.assertEqual(zf.read("important_id.png"), png_bytes)

        # Update favorite & metadata
        status, _, patch_body = self._request(
            "PATCH",
            f"/api/images/{image_id}",
            body=json.dumps({"favorite": True, "title": "Updated ID"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        updated = json.loads(patch_body.decode("utf-8"))["image"]
        self.assertTrue(updated["favorite"])
        self.assertEqual(updated["title"], "Updated ID")

        # Delete
        status, _, _ = self._request("DELETE", f"/api/images/{image_id}")
        self.assertEqual(status, 200)
        status, _, after_body = self._request("GET", "/api/images")
        self.assertEqual(json.loads(after_body.decode("utf-8"))["images"], [])

    def test_contacts_write_save_edit_redownload_and_import(self) -> None:
        # Write and save contact
        payload = {
            "name": "Aarav Kumar",
            "phone": "+91 98765 00000",
            "email": "aarav@example.com",
            "address": "Hyderabad, India",
            "category": "Family",
            "notes": "Brother",
            "favorite": True,
        }
        status, _, body = self._request(
            "POST",
            "/api/contacts",
            body=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 201)
        contact = json.loads(body.decode("utf-8"))["contact"]
        cid = contact["id"]
        self.assertEqual(contact["name"], "Aarav Kumar")
        self.assertTrue(contact["favorite"])

        # Redownload single vCard
        status, headers, vcf_bytes = self._request("GET", f"/api/contacts/{cid}/vcard")
        self.assertEqual(status, 200)
        self.assertIn("attachment;", headers.get("Content-Disposition", ""))
        vcf_text = vcf_bytes.decode("utf-8")
        self.assertIn("FN:Aarav Kumar", vcf_text)
        self.assertIn("TEL;TYPE=CELL:+91 98765 00000", vcf_text)

        # Redownload CSV & JSON exports
        status, _, csv_bytes = self._request("GET", "/api/contacts/export?format=csv")
        self.assertEqual(status, 200)
        self.assertIn("Aarav Kumar", csv_bytes.decode("utf-8-sig"))

        status, _, json_bytes = self._request("GET", "/api/contacts/export?format=json")
        self.assertEqual(status, 200)
        exported = json.loads(json_bytes.decode("utf-8"))["contacts"]
        self.assertEqual(len(exported), 1)

        # Edit contact
        status, _, put_body = self._request(
            "PUT",
            f"/api/contacts/{cid}",
            body=json.dumps({"phone": "+91 99999 11111"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(put_body.decode("utf-8"))["contact"]["phone"], "+91 99999 11111")

        # Validation: empty name fails
        status, _, _ = self._request(
            "POST",
            "/api/contacts",
            body=json.dumps({"name": "   "}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)

        # Delete and re-import
        status, _, _ = self._request("DELETE", f"/api/contacts/{cid}")
        self.assertEqual(status, 200)

        status, _, imp_body = self._request(
            "POST",
            "/api/contacts/import",
            body=json.dumps({"contacts": exported}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(imp_body.decode("utf-8"))["imported_count"], 1)

    def test_pwa_and_app_download_options(self) -> None:
        # Health returns LAN URL
        status, _, health_body = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        health = json.loads(health_body.decode("utf-8"))
        self.assertIn("lan_url", health)
        self.assertTrue(health["lan_url"].startswith("http://"))

        # PWA manifest, service worker, and icon
        status, headers, manifest_body = self._request("GET", "/manifest.webmanifest")
        self.assertEqual(status, 200)
        self.assertIn("manifest+json", headers.get("Content-Type", ""))
        manifest = json.loads(manifest_body.decode("utf-8"))
        self.assertEqual(manifest["short_name"], "Chaitu Vault")

        status, _, _ = self._request("GET", "/sw.js")
        self.assertEqual(status, 200)

        status, headers, icon_body = self._request("GET", "/icons/icon-192.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertTrue(icon_body.startswith(b"\x89PNG"))

        # Download offline portable mobile HTML
        status, headers, mobile_html = self._request("GET", "/api/app/download-mobile-html")
        self.assertEqual(status, 200)
        self.assertIn("chaitu-vault-mobile.html", headers.get("Content-Disposition", ""))
        self.assertIn(b"window.__CHAITU_OFFLINE_APP__ = true;", mobile_html)

        # Download full app bundle ZIP
        status, headers, bundle_zip = self._request("GET", "/api/app/download-bundle")
        self.assertEqual(status, 200)
        self.assertIn("chaitu-vault-app.zip", headers.get("Content-Disposition", ""))
        with zipfile.ZipFile(io.BytesIO(bundle_zip), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("chaitu-vault/server.py", names)
            self.assertIn("chaitu-vault/qr.py", names)
            self.assertIn("chaitu-vault/public/manifest.webmanifest", names)

        # LAN QR SVG endpoint
        status, headers, qr_svg = self._request("GET", "/api/app/lan-qr.svg")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/svg+xml; charset=utf-8")
        self.assertTrue(qr_svg.startswith(b"<svg "))
        self.assertIn(b"<rect ", qr_svg)


if __name__ == "__main__":
    unittest.main()

