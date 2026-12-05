# Chaitu Vault ✨

Your first project — a personal local web app to save **unlimited important images** and **write & save your contacts list**, with rich animations and one-click redownload anytime.

## Features

- **Unlimited Image Vault**:
  - Drag & drop or pick multiple images at once (`PNG`, `JPG`, `WEBP`, `GIF`, `SVG`, etc.).
  - Images are saved directly to your computer inside `storage/images/` (limited only by your disk space!).
  - Search by title/filename/notes, filter by category (`Personal`, `Documents`, `Family`, `Memories`, `Work`, `IDs`), and star favorites.
  - Fullscreen animated Lightbox preview with keyboard navigation (`←`, `→`, `Esc`).
  - **Redownload** any individual image in original quality, or **Redownload All (ZIP)** in one click.

- **Contacts List (Write & Save)**:
  - Write contact details (Full Name, Phone, Email, Group, Address, Notes) and click **Save Contact**.
  - Edit, search, favorite, copy phone/email in one click.
  - **Redownload** any single contact as a `.vcf` (vCard) file for Android/iPhone/Windows Contacts.
  - **Redownload All Contacts** as `.vcf`, `.csv` (Excel), or `.json` (and restore `.json` backups).

- **Animations**:
  - Floating ambient background orbs, smooth sliding tab indicator, staggered card pop-in animations, animated drag-and-drop zone, light/dark mode switch, and celebratory confetti bursts when saving images or contacts!

- **Install on Mobile & Download Options**:
  - **Install as App (PWA)**: Click **📲 Install App** in the top bar, or open the **Mobile Wi-Fi Link** (shown inside **Download Options**) on your phone's Chrome/Safari and tap **Install app** / **Add to Home Screen**.
  - **Download Offline Mobile App (`.html`)**: Download a single portable `chaitu-vault-mobile.html` file that runs offline on your phone using browser IndexedDB.
  - **Download Full App Package (`.zip`)**: Download the full project folder anytime.

## How to Run

1. **Option A (Easiest on Windows):** Double-click `start.bat` — it starts the app and opens your browser automatically.
2. **Option B (Terminal):**
   ```powershell
   python server.py
   ```
   Then open [http://127.0.0.1:8074](http://127.0.0.1:8074) in your browser.

## Project Structure

- `server.py` — Local Python 3.12 server & SQLite database manager (zero external packages needed)
- `public/index.html` — App layout
- `public/styles.css` — Theme variables, glassmorphism, and CSS animations
- `public/app.js` — Image upload, lightbox, contacts editor, and confetti animations
- `storage/` — Created automatically when you save data (`vault.db` + `images/`)
- `tests/test_server.py` — Automated API & storage tests

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

