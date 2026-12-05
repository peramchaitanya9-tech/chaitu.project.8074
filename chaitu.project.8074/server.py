"""
Chaitu Vault — Local backend server for unlimited image storage & contacts management.
Uses Python 3.12 standard library only (http.server, sqlite3, zipfile, pathlib).
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import json
import mimetypes
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import urllib.parse
import uuid
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from qr import render_qr_svg

ROOT_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT_DIR / "public"
DEFAULT_STORAGE_DIR = ROOT_DIR / "storage"
DEFAULT_PORT = 8074

ALLOWED_IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".bmp",
    ".avif",
    ".ico",
    ".tiff",
    ".tif",
}

MAX_SINGLE_UPLOAD_BYTES = 250 * 1024 * 1024  # 250 MB per individual image


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def get_lan_ip() -> str:
    """Best-effort local network IPv4 address for mobile Wi-Fi access."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def build_app_bundle_zip(root_dir: Path = ROOT_DIR) -> Path:
    """Package the Chaitu Vault application files into a portable ZIP archive."""
    tmp = tempfile.NamedTemporaryFile(prefix="chaitu_vault_app_", suffix=".zip", delete=False)
    tmp_path = Path(tmp.name)
    tmp.close()

    include_files = ["server.py", "qr.py", "start.bat", "install-shortcut.bat", "README.md", "tests/test_server.py"]
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in include_files:
            fp = root_dir / rel
            if fp.is_file():
                zf.write(fp, arcname=f"chaitu-vault/{rel}")
        pub = root_dir / "public"
        if pub.is_dir():
            for fp in pub.rglob("*"):
                if fp.is_file():
                    zf.write(fp, arcname=f"chaitu-vault/public/{fp.relative_to(pub).as_posix()}")
    return tmp_path


def build_offline_mobile_html(public_dir: Path = PUBLIC_DIR) -> bytes:
    """Build a single self-contained HTML file that runs offline on mobile via IndexedDB."""
    html = (public_dir / "index.html").read_text(encoding="utf-8")
    css = (public_dir / "styles.css").read_text(encoding="utf-8")
    js = (public_dir / "app.js").read_text(encoding="utf-8")

    html = html.replace('<link rel="manifest" href="/manifest.webmanifest" />', "")
    html = html.replace('<link rel="apple-touch-icon" href="/icons/icon-180.png" />', "")
    html = html.replace(
        '<link rel="stylesheet" href="/styles.css" />',
        f"<style>\n{css}\n</style>",
    )
    html = html.replace(
        '<script src="/app.js"></script>',
        f"<script>\nwindow.__CHAITU_OFFLINE_APP__ = true;\n{js}\n</script>",
    )
    return html.encode("utf-8")


def sanitize_filename(name: str, fallback: str = "image.png") -> str:
    """Keep a safe, readable filename without path separators."""
    cleaned = Path(name or "").name.strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", cleaned)
    return cleaned or fallback


def escape_vcard(value: str) -> str:
    """Escape special characters for vCard 3.0 fields."""
    return (
        value.replace("\\", "\\\\")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def contact_to_vcard(contact: dict[str, Any]) -> str:
    """Format a contact dictionary as a vCard 3.0 entry."""
    lines = [
        "BEGIN:VCARD",
        "VERSION:3.0",
        f"FN:{escape_vcard(contact.get('name', ''))}",
        f"N:{escape_vcard(contact.get('name', ''))};;;;",
    ]
    if contact.get("phone"):
        lines.append(f"TEL;TYPE=CELL:{contact['phone'].strip()}")
    if contact.get("email"):
        lines.append(f"EMAIL;TYPE=INTERNET:{contact['email'].strip()}")
    if contact.get("address"):
        lines.append(f"ADR;TYPE=HOME:;;{escape_vcard(contact['address'].strip())};;;;")
    if contact.get("category"):
        lines.append(f"CATEGORIES:{escape_vcard(contact['category'].strip())}")
    if contact.get("notes"):
        lines.append(f"NOTE:{escape_vcard(contact['notes'].strip())}")
    lines.append("END:VCARD")
    return "\r\n".join(lines) + "\r\n"


class VaultStore:
    """Thread-safe SQLite + disk storage manager for images and contacts."""

    def __init__(self, storage_dir: Path) -> None:
        self.storage_dir = Path(storage_dir)
        self.images_dir = self.storage_dir / "images"
        self.db_path = self.storage_dir / "vault.db"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    @contextlib.contextmanager
    def _db(self):
        with self._lock:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA foreign_keys=ON;")
                with conn:
                    yield conn
            finally:
                conn.close()

    def _init_db(self) -> None:
        with self._db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS images (
                    id TEXT PRIMARY KEY,
                    original_name TEXT NOT NULL,
                    stored_name TEXT NOT NULL UNIQUE,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'Personal',
                    notes TEXT NOT NULL DEFAULT '',
                    favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS contacts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    address TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT 'Personal',
                    notes TEXT NOT NULL DEFAULT '',
                    favorite INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def get_stats(self) -> dict[str, Any]:
        with self._db() as conn:
            img_row = conn.execute(
                "SELECT COUNT(*) AS count, COALESCE(SUM(size_bytes), 0) AS total_bytes, "
                "COALESCE(SUM(favorite), 0) AS favorites FROM images"
            ).fetchone()
            cnt_row = conn.execute(
                "SELECT COUNT(*) AS count, COALESCE(SUM(favorite), 0) AS favorites FROM contacts"
            ).fetchone()
        return {
            "images_count": img_row["count"],
            "images_bytes": img_row["total_bytes"],
            "images_favorites": img_row["favorites"],
            "contacts_count": cnt_row["count"],
            "contacts_favorites": cnt_row["favorites"],
            "storage_path": str(self.storage_dir),
        }

    # --- Images ---

    def list_images(
        self, query: str = "", category: str = "", favorite_only: bool = False
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM images WHERE 1=1"
        params: list[Any] = []
        if query:
            like = f"%{query.strip()}%"
            sql += " AND (title LIKE ? OR original_name LIKE ? OR notes LIKE ? OR category LIKE ?)"
            params.extend([like, like, like, like])
        if category and category.lower() != "all":
            sql += " AND LOWER(category) = LOWER(?)"
            params.append(category.strip())
        if favorite_only:
            sql += " AND favorite = 1"
        sql += " ORDER BY favorite DESC, created_at DESC"

        with self._db() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_image(r) for r in rows]

    def get_image(self, image_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        return self._row_to_image(row) if row else None

    def create_image(
        self,
        raw_bytes: bytes,
        original_name: str,
        mime_type: str,
        title: str = "",
        category: str = "Personal",
        notes: str = "",
    ) -> dict[str, Any]:
        safe_orig = sanitize_filename(original_name, "image.png")
        ext = Path(safe_orig).suffix.lower()
        if not ext and mime_type:
            guessed = mimetypes.guess_extension(mime_type.split(";")[0].strip())
            ext = guessed or ""
        if ext == ".jpe":
            ext = ".jpg"
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            if mime_type.startswith("image/"):
                ext = ".png"
            else:
                raise ValueError(f"Unsupported image format: {ext or mime_type}")

        image_id = uuid.uuid4().hex
        stored_name = f"{image_id}{ext}"
        target_path = self.images_dir / stored_name
        target_path.write_bytes(raw_bytes)

        resolved_mime = (
            mime_type.split(";")[0].strip()
            if mime_type and mime_type.startswith("image/")
            else (mimetypes.guess_type(safe_orig)[0] or "image/png")
        )
        clean_title = title.strip() or Path(safe_orig).stem or "Untitled Image"
        clean_category = category.strip() or "Personal"
        now = utc_now_iso()

        try:
            with self._db() as conn:
                conn.execute(
                    """
                    INSERT INTO images (
                        id, original_name, stored_name, mime_type, size_bytes,
                        title, category, notes, favorite, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        image_id,
                        safe_orig,
                        stored_name,
                        resolved_mime,
                        len(raw_bytes),
                        clean_title,
                        clean_category,
                        notes.strip(),
                        now,
                    ),
                )
        except Exception:
            target_path.unlink(missing_ok=True)
            raise

        created = self.get_image(image_id)
        assert created is not None
        return created

    def update_image(self, image_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_image(image_id)
        if not existing:
            return None

        title = str(payload.get("title", existing["title"])).strip() or existing["title"]
        category = str(payload.get("category", existing["category"])).strip() or "Personal"
        notes = str(payload.get("notes", existing["notes"])).strip()
        favorite = 1 if payload.get("favorite", existing["favorite"]) else 0

        with self._db() as conn:
            conn.execute(
                "UPDATE images SET title = ?, category = ?, notes = ?, favorite = ? WHERE id = ?",
                (title, category, notes, favorite, image_id),
            )
        return self.get_image(image_id)

    def delete_image(self, image_id: str) -> bool:
        existing = self.get_image(image_id)
        if not existing:
            return False
        file_path = self.images_dir / existing["stored_name"]
        with self._db() as conn:
            conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
        file_path.unlink(missing_ok=True)
        return True

    def build_images_zip(self) -> Path:
        """Create a temporary ZIP archive of all stored images and return its path."""
        images = self.list_images()
        tmp = tempfile.NamedTemporaryFile(prefix="chaitu_vault_images_", suffix=".zip", delete=False)
        tmp_path = Path(tmp.name)
        tmp.close()

        used_names: set[str] = set()
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, img in enumerate(images, start=1):
                src = self.images_dir / img["stored_name"]
                if not src.exists():
                    continue
                base_name = sanitize_filename(img["original_name"], f"image_{idx}.png")
                arc_name = base_name
                if arc_name in used_names:
                    stem = Path(base_name).stem
                    suffix = Path(base_name).suffix
                    arc_name = f"{stem}_{idx}{suffix}"
                used_names.add(arc_name)
                zf.write(src, arcname=arc_name)
        return tmp_path

    @staticmethod
    def _row_to_image(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "original_name": row["original_name"],
            "stored_name": row["stored_name"],
            "mime_type": row["mime_type"],
            "size_bytes": row["size_bytes"],
            "title": row["title"],
            "category": row["category"],
            "notes": row["notes"],
            "favorite": bool(row["favorite"]),
            "created_at": row["created_at"],
            "view_url": f"/api/images/{row['id']}/view",
            "download_url": f"/api/images/{row['id']}/download",
        }

    # --- Contacts ---

    def list_contacts(
        self, query: str = "", category: str = "", favorite_only: bool = False
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM contacts WHERE 1=1"
        params: list[Any] = []
        if query:
            like = f"%{query.strip()}%"
            sql += (
                " AND (name LIKE ? OR phone LIKE ? OR email LIKE ? "
                "OR address LIKE ? OR notes LIKE ? OR category LIKE ?)"
            )
            params.extend([like, like, like, like, like, like])
        if category and category.lower() != "all":
            sql += " AND LOWER(category) = LOWER(?)"
            params.append(category.strip())
        if favorite_only:
            sql += " AND favorite = 1"
        sql += " ORDER BY favorite DESC, LOWER(name) ASC"

        with self._db() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_contact(r) for r in rows]

    def get_contact(self, contact_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        return self._row_to_contact(row) if row else None

    def create_contact(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name", "")).strip()
        if not name:
            raise ValueError("Contact name is required.")

        contact_id = uuid.uuid4().hex
        now = utc_now_iso()
        with self._db() as conn:
            conn.execute(
                """
                INSERT INTO contacts (
                    id, name, phone, email, address, category, notes, favorite, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    contact_id,
                    name,
                    str(payload.get("phone", "")).strip(),
                    str(payload.get("email", "")).strip(),
                    str(payload.get("address", "")).strip(),
                    str(payload.get("category", "Personal")).strip() or "Personal",
                    str(payload.get("notes", "")).strip(),
                    1 if payload.get("favorite") else 0,
                    now,
                    now,
                ),
            )
        created = self.get_contact(contact_id)
        assert created is not None
        return created

    def update_contact(self, contact_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_contact(contact_id)
        if not existing:
            return None

        name = str(payload.get("name", existing["name"])).strip()
        if not name:
            raise ValueError("Contact name cannot be empty.")

        with self._db() as conn:
            conn.execute(
                """
                UPDATE contacts
                SET name = ?, phone = ?, email = ?, address = ?,
                    category = ?, notes = ?, favorite = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    name,
                    str(payload.get("phone", existing["phone"])).strip(),
                    str(payload.get("email", existing["email"])).strip(),
                    str(payload.get("address", existing["address"])).strip(),
                    str(payload.get("category", existing["category"])).strip() or "Personal",
                    str(payload.get("notes", existing["notes"])).strip(),
                    1 if payload.get("favorite", existing["favorite"]) else 0,
                    utc_now_iso(),
                    contact_id,
                ),
            )
        return self.get_contact(contact_id)

    def delete_contact(self, contact_id: str) -> bool:
        with self._db() as conn:
            cur = conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
            return cur.rowcount > 0

    def import_contacts(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        created: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            created.append(self.create_contact(item))
        return created

    @staticmethod
    def _row_to_contact(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "phone": row["phone"],
            "email": row["email"],
            "address": row["address"],
            "category": row["category"],
            "notes": row["notes"],
            "favorite": bool(row["favorite"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "vcard_url": f"/api/contacts/{row['id']}/vcard",
        }


def make_handler(store: VaultStore, public_dir: Path) -> type[BaseHTTPRequestHandler]:
    """Create a request handler bound to a VaultStore and static directory."""

    class VaultRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep server console tidy while still logging requests
            super().log_message(format, *args)

        def _send_json(self, status: int, data: Any) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            download_name: str | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if download_name:
                ascii_fallback = download_name.encode("ascii", "ignore").decode("ascii") or "download"
                ascii_fallback = ascii_fallback.replace('"', "_")
                utf8_quoted = urllib.parse.quote(download_name)
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_quoted}',
                )
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, file_path: Path, content_type: str, download_name: str | None = None) -> None:
            if not file_path.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found"})
                return
            size = file_path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            if download_name:
                ascii_fallback = download_name.encode("ascii", "ignore").decode("ascii") or "download"
                ascii_fallback = ascii_fallback.replace('"', "_")
                utf8_quoted = urllib.parse.quote(download_name)
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_quoted}',
                )
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            with file_path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile, length=64 * 1024)

        def _read_body(self, max_bytes: int = MAX_SINGLE_UPLOAD_BYTES) -> bytes:
            length_header = self.headers.get("Content-Length")
            if not length_header:
                return b""
            length = int(length_header)
            if length < 0 or length > max_bytes:
                raise ValueError("Payload size exceeds allowed limit.")
            return self.rfile.read(length)

        def _read_json(self) -> dict[str, Any]:
            raw = self._read_body(max_bytes=10 * 1024 * 1024)
            if not raw:
                return {}
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected JSON object.")
            return data

        def _serve_static(self, rel_path: str) -> None:
            clean_rel = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
            candidate = (public_dir / clean_rel).resolve()
            if not candidate.is_relative_to(public_dir.resolve()) or not candidate.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            mime, _ = mimetypes.guess_type(str(candidate))
            if candidate.suffix == ".js":
                mime = "application/javascript; charset=utf-8"
            elif candidate.suffix == ".css":
                mime = "text/css; charset=utf-8"
            elif candidate.suffix == ".html":
                mime = "text/html; charset=utf-8"
            elif candidate.suffix == ".webmanifest":
                mime = "application/manifest+json; charset=utf-8"
            self._send_file(candidate, mime or "application/octet-stream")

        # --- HTTP Verbs ---

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            q = qs.get("q", [""])[0]
            category = qs.get("category", [""])[0]
            fav = qs.get("favorite", ["false"])[0].lower() == "true"

            if path == "/api/health":
                lan_ip = get_lan_ip()
                port = self.server.server_address[1]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "lan_url": f"http://{lan_ip}:{port}",
                        "local_url": f"http://127.0.0.1:{port}",
                        "stats": store.get_stats(),
                    },
                )
                return

            if path == "/api/app/download-bundle":
                zip_path = build_app_bundle_zip(public_dir.parent)
                try:
                    self._send_file(
                        zip_path,
                        "application/zip",
                        download_name="chaitu-vault-app.zip",
                    )
                finally:
                    zip_path.unlink(missing_ok=True)
                return

            if path == "/api/app/download-mobile-html":
                html_bytes = build_offline_mobile_html(public_dir)
                self._send_bytes(
                    HTTPStatus.OK,
                    html_bytes,
                    "text/html; charset=utf-8",
                    download_name="chaitu-vault-mobile.html",
                )
                return

            if path == "/api/app/lan-qr.svg":
                lan_ip = get_lan_ip()
                port = self.server.server_address[1]
                svg = render_qr_svg(f"http://{lan_ip}:{port}")
                self._send_bytes(
                    HTTPStatus.OK,
                    svg.encode("utf-8"),
                    "image/svg+xml; charset=utf-8",
                )
                return

            if path == "/api/images":
                self._send_json(
                    HTTPStatus.OK,
                    {"images": store.list_images(query=q, category=category, favorite_only=fav)},
                )
                return

            if path == "/api/images/download-all":
                zip_path = store.build_images_zip()
                try:
                    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                    self._send_file(
                        zip_path,
                        "application/zip",
                        download_name=f"chaitu_vault_images_{stamp}.zip",
                    )
                finally:
                    zip_path.unlink(missing_ok=True)
                return

            img_view_match = re.fullmatch(r"/api/images/([a-f0-9]+)/(view|download)", path)
            if img_view_match:
                image_id, mode = img_view_match.group(1), img_view_match.group(2)
                img = store.get_image(image_id)
                if not img:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Image not found"})
                    return
                file_path = store.images_dir / img["stored_name"]
                dl_name = img["original_name"] if mode == "download" else None
                self._send_file(file_path, img["mime_type"], download_name=dl_name)
                return

            if path == "/api/contacts":
                self._send_json(
                    HTTPStatus.OK,
                    {"contacts": store.list_contacts(query=q, category=category, favorite_only=fav)},
                )
                return

            if path == "/api/contacts/export":
                fmt = qs.get("format", ["vcf"])[0].lower()
                contacts = store.list_contacts()
                stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
                if fmt == "vcf":
                    content = "".join(contact_to_vcard(c) for c in contacts).encode("utf-8")
                    self._send_bytes(
                        HTTPStatus.OK,
                        content,
                        "text/vcard; charset=utf-8",
                        download_name=f"contacts_{stamp}.vcf",
                    )
                elif fmt == "csv":
                    buf = io.StringIO()
                    writer = csv.writer(buf)
                    writer.writerow(
                        ["Name", "Phone", "Email", "Address", "Category", "Notes", "Favorite"]
                    )
                    for c in contacts:
                        writer.writerow(
                            [
                                c["name"],
                                c["phone"],
                                c["email"],
                                c["address"],
                                c["category"],
                                c["notes"],
                                "Yes" if c["favorite"] else "No",
                            ]
                        )
                    self._send_bytes(
                        HTTPStatus.OK,
                        buf.getvalue().encode("utf-8-sig"),
                        "text/csv; charset=utf-8",
                        download_name=f"contacts_{stamp}.csv",
                    )
                elif fmt == "json":
                    payload = json.dumps({"contacts": contacts}, indent=2, ensure_ascii=False).encode(
                        "utf-8"
                    )
                    self._send_bytes(
                        HTTPStatus.OK,
                        payload,
                        "application/json; charset=utf-8",
                        download_name=f"contacts_{stamp}.json",
                    )
                else:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Unsupported export format"})
                return

            vcard_match = re.fullmatch(r"/api/contacts/([a-f0-9]+)/vcard", path)
            if vcard_match:
                contact = store.get_contact(vcard_match.group(1))
                if not contact:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contact not found"})
                    return
                safe_name = sanitize_filename(f"{contact['name']}.vcf", "contact.vcf")
                self._send_bytes(
                    HTTPStatus.OK,
                    contact_to_vcard(contact).encode("utf-8"),
                    "text/vcard; charset=utf-8",
                    download_name=safe_name,
                )
                return

            if path.startswith("/api/"):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"})
                return

            self._serve_static(path)

        def do_POST(self) -> None:
            path = urllib.parse.urlparse(self.path).path

            if path == "/api/images":
                try:
                    raw_bytes = self._read_body()
                    if not raw_bytes:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Empty image upload"})
                        return
                    original_name = urllib.parse.unquote(
                        self.headers.get("X-File-Name", "image.png")
                    )
                    title = urllib.parse.unquote(self.headers.get("X-Title", ""))
                    category = urllib.parse.unquote(self.headers.get("X-Category", "Personal"))
                    notes = urllib.parse.unquote(self.headers.get("X-Notes", ""))
                    mime_type = self.headers.get("Content-Type", "image/png")

                    created = store.create_image(
                        raw_bytes=raw_bytes,
                        original_name=original_name,
                        mime_type=mime_type,
                        title=title,
                        category=category,
                        notes=notes,
                    )
                    self._send_json(
                        HTTPStatus.CREATED, {"image": created, "stats": store.get_stats()}
                    )
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/contacts":
                try:
                    data = self._read_json()
                    created = store.create_contact(data)
                    self._send_json(
                        HTTPStatus.CREATED, {"contact": created, "stats": store.get_stats()}
                    )
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            if path == "/api/contacts/import":
                try:
                    data = self._read_json()
                    items = data.get("contacts")
                    if not isinstance(items, list):
                        raise ValueError("Expected 'contacts' list in JSON body.")
                    imported = store.import_contacts(items)
                    self._send_json(
                        HTTPStatus.CREATED,
                        {
                            "imported_count": len(imported),
                            "contacts": imported,
                            "stats": store.get_stats(),
                        },
                    )
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"})

        def do_PATCH(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            img_match = re.fullmatch(r"/api/images/([a-f0-9]+)", path)
            if img_match:
                try:
                    data = self._read_json()
                    updated = store.update_image(img_match.group(1), data)
                    if not updated:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Image not found"})
                        return
                    self._send_json(HTTPStatus.OK, {"image": updated, "stats": store.get_stats()})
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"})

        def do_PUT(self) -> None:
            path = urllib.parse.urlparse(self.path).path
            cnt_match = re.fullmatch(r"/api/contacts/([a-f0-9]+)", path)
            if cnt_match:
                try:
                    data = self._read_json()
                    updated = store.update_contact(cnt_match.group(1), data)
                    if not updated:
                        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contact not found"})
                        return
                    self._send_json(
                        HTTPStatus.OK, {"contact": updated, "stats": store.get_stats()}
                    )
                except (ValueError, json.JSONDecodeError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"})

        def do_DELETE(self) -> None:
            path = urllib.parse.urlparse(self.path).path

            img_match = re.fullmatch(r"/api/images/([a-f0-9]+)", path)
            if img_match:
                deleted = store.delete_image(img_match.group(1))
                if not deleted:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Image not found"})
                    return
                self._send_json(HTTPStatus.OK, {"deleted": True, "stats": store.get_stats()})
                return

            cnt_match = re.fullmatch(r"/api/contacts/([a-f0-9]+)", path)
            if cnt_match:
                deleted = store.delete_contact(cnt_match.group(1))
                if not deleted:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contact not found"})
                    return
                self._send_json(HTTPStatus.OK, {"deleted": True, "stats": store.get_stats()})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "API endpoint not found"})

    return VaultRequestHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    storage_dir: Path = DEFAULT_STORAGE_DIR,
    public_dir: Path = PUBLIC_DIR,
) -> tuple[ThreadingHTTPServer, VaultStore]:
    """Initialize VaultStore and bind a ThreadingHTTPServer."""
    store = VaultStore(storage_dir)
    handler = make_handler(store, public_dir)
    server = ThreadingHTTPServer((host, port), handler)
    return server, store


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", DEFAULT_PORT))
    server, store = create_server(host=host, port=port)
    lan_ip = get_lan_ip()
    print(f"Chaitu Vault running locally:  http://127.0.0.1:{port}")
    print(f"Open on Mobile (same Wi-Fi):   http://{lan_ip}:{port}")
    print(f"Saving images & contacts in:   {store.storage_dir}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Chaitu Vault...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
