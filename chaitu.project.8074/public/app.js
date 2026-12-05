/* =========================================================
   Chaitu Vault — Frontend Logic, PWA Install & Offline Mode
   ========================================================= */

const OFFLINE_MODE = Boolean(
  window.__CHAITU_OFFLINE_APP__ || window.location.protocol === "file:"
);

const state = {
  activeTab: "images",
  images: [],
  imageQuery: "",
  imageCategory: "all",
  imageFavOnly: false,
  contacts: [],
  contactQuery: "",
  contactCategory: "all",
  contactFavOnly: false,
  lightboxIndex: -1,
  deferredInstallPrompt: null,
  lanUrl: "",
  objectUrls: new Map(),
};

const AVATAR_GRADIENTS = [
  ["#6366f1", "#06b6d4"],
  ["#ec4899", "#f59e0b"],
  ["#10b981", "#06b6d4"],
  ["#8b5cf6", "#ec4899"],
  ["#3b82f6", "#6366f1"],
  ["#f97316", "#ef4444"],
];

// ---------- Helpers ----------

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / Math.pow(1024, idx);
  return `${value >= 10 || idx === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[idx]}`;
}

function formatDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function getInitials(name) {
  const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function gradientForName(name) {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  }
  return AVATAR_GRADIENTS[hash % AVATAR_GRADIENTS.length];
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

function escapeVcard(value) {
  return String(value || "")
    .replace(/\\/g, "\\\\")
    .replace(/\r\n/g, "\n")
    .replace(/\r/g, "\n")
    .replace(/\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

function contactToVcard(contact) {
  const lines = [
    "BEGIN:VCARD",
    "VERSION:3.0",
    `FN:${escapeVcard(contact.name)}`,
    `N:${escapeVcard(contact.name)};;;;`,
  ];
  if (contact.phone) lines.push(`TEL;TYPE=CELL:${contact.phone.trim()}`);
  if (contact.email) lines.push(`EMAIL;TYPE=INTERNET:${contact.email.trim()}`);
  if (contact.address) lines.push(`ADR;TYPE=HOME:;;${escapeVcard(contact.address.trim())};;;;`);
  if (contact.category) lines.push(`CATEGORIES:${escapeVcard(contact.category.trim())}`);
  if (contact.notes) lines.push(`NOTE:${escapeVcard(contact.notes.trim())}`);
  lines.push("END:VCARD");
  return `${lines.join("\r\n")}\r\n`;
}

function showToast(message, icon = "✨") {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = "toast";
  toast.innerHTML = `<span>${icon}</span><span></span>`;
  toast.querySelectorAll("span")[1].textContent = message;
  container.appendChild(toast);

  setTimeout(() => {
    toast.classList.add("toast-out");
    setTimeout(() => toast.remove(), 300);
  }, 3200);
}

// ---------- Confetti Celebration Animation ----------

const confetti = {
  particles: [],
  running: false,
  launch(count = 42) {
    const canvas = document.getElementById("confetti-canvas");
    if (!canvas) return;
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    const colors = ["#6366f1", "#22d3ee", "#ec4899", "#10b981", "#f59e0b"];

    for (let i = 0; i < count; i++) {
      this.particles.push({
        x: canvas.width * (0.3 + Math.random() * 0.4),
        y: canvas.height * 0.35,
        vx: (Math.random() - 0.5) * 11,
        vy: -Math.random() * 10 - 3,
        size: 5 + Math.random() * 6,
        color: colors[i % colors.length],
        rot: Math.random() * Math.PI * 2,
        vRot: (Math.random() - 0.5) * 0.25,
        life: 1,
      });
    }
    if (!this.running) {
      this.running = true;
      requestAnimationFrame(() => this.tick());
    }
  },
  tick() {
    const canvas = document.getElementById("confetti-canvas");
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    this.particles = this.particles.filter((p) => p.life > 0.02);
    for (const p of this.particles) {
      p.x += p.vx;
      p.y += p.vy;
      p.vy += 0.32;
      p.rot += p.vRot;
      p.life *= 0.972;

      ctx.save();
      ctx.globalAlpha = p.life;
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      ctx.fillStyle = p.color;
      ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.65);
      ctx.restore();
    }

    if (this.particles.length > 0) {
      requestAnimationFrame(() => this.tick());
    } else {
      this.running = false;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
  },
};

// ---------- Offline IndexedDB Storage Engine (Mobile Standalone Mode) ----------

const idbStore = {
  dbPromise: null,
  open() {
    if (this.dbPromise) return this.dbPromise;
    this.dbPromise = new Promise((resolve, reject) => {
      const req = indexedDB.open("chaitu-vault-offline", 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains("images")) {
          db.createObjectStore("images", { keyPath: "id" });
        }
        if (!db.objectStoreNames.contains("contacts")) {
          db.createObjectStore("contacts", { keyPath: "id" });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
    return this.dbPromise;
  },
  async getAll(storeName) {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, "readonly");
      const req = tx.objectStore(storeName).getAll();
      req.onsuccess = () => resolve(req.result || []);
      req.onerror = () => reject(req.error);
    });
  },
  async get(storeName, id) {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, "readonly");
      const req = tx.objectStore(storeName).get(id);
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
  },
  async put(storeName, item) {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, "readwrite");
      tx.objectStore(storeName).put(item);
      tx.oncomplete = () => resolve(item);
      tx.onerror = () => reject(tx.error);
    });
  },
  async delete(storeName, id) {
    const db = await this.open();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(storeName, "readwrite");
      tx.objectStore(storeName).delete(id);
      tx.oncomplete = () => resolve(true);
      tx.onerror = () => reject(tx.error);
    });
  },
};

function makeId() {
  if (crypto.randomUUID) return crypto.randomUUID().replace(/-/g, "");
  return `${Date.now().toString(16)}${Math.random().toString(16).slice(2, 10)}`;
}

function hydrateOfflineImage(record) {
  let url = state.objectUrls.get(record.id);
  if (!url && record.blob) {
    url = URL.createObjectURL(record.blob);
    state.objectUrls.set(record.id, url);
  }
  return {
    ...record,
    view_url: url,
    download_url: url,
  };
}

const offlineBackend = {
  async getHealth() {
    const [images, contacts] = await Promise.all([
      idbStore.getAll("images"),
      idbStore.getAll("contacts"),
    ]);
    return {
      status: "ok",
      lan_url: "",
      stats: {
        images_count: images.length,
        images_bytes: images.reduce((acc, i) => acc + (i.size_bytes || 0), 0),
        contacts_count: contacts.length,
      },
    };
  },
  async listImages(q, category, favoriteOnly) {
    let rows = await idbStore.getAll("images");
    const ql = (q || "").trim().toLowerCase();
    if (ql) {
      rows = rows.filter(
        (r) =>
          (r.title || "").toLowerCase().includes(ql) ||
          (r.original_name || "").toLowerCase().includes(ql) ||
          (r.notes || "").toLowerCase().includes(ql) ||
          (r.category || "").toLowerCase().includes(ql)
      );
    }
    if (category && category !== "all") {
      rows = rows.filter((r) => (r.category || "").toLowerCase() === category.toLowerCase());
    }
    if (favoriteOnly) rows = rows.filter((r) => Boolean(r.favorite));
    rows.sort((a, b) => Number(b.favorite) - Number(a.favorite) || b.created_at.localeCompare(a.created_at));
    return rows.map(hydrateOfflineImage);
  },
  async createImage(file, { title, category, notes }) {
    const id = makeId();
    const cleanTitle = (title || "").trim() || file.name.replace(/\.[^.]+$/, "") || "Untitled Image";
    const record = {
      id,
      original_name: file.name || "image.png",
      mime_type: file.type || "image/png",
      size_bytes: file.size || 0,
      title: cleanTitle,
      category: category || "Personal",
      notes: (notes || "").trim(),
      favorite: false,
      created_at: new Date().toISOString(),
      blob: file,
    };
    await idbStore.put("images", record);
    return hydrateOfflineImage(record);
  },
  async updateImage(id, patch) {
    const existing = await idbStore.get("images", id);
    if (!existing) return null;
    const updated = {
      ...existing,
      title: patch.title !== undefined ? String(patch.title).trim() || existing.title : existing.title,
      category: patch.category !== undefined ? String(patch.category) : existing.category,
      notes: patch.notes !== undefined ? String(patch.notes).trim() : existing.notes,
      favorite: patch.favorite !== undefined ? Boolean(patch.favorite) : existing.favorite,
    };
    await idbStore.put("images", updated);
    return hydrateOfflineImage(updated);
  },
  async deleteImage(id) {
    const url = state.objectUrls.get(id);
    if (url) {
      URL.revokeObjectURL(url);
      state.objectUrls.delete(id);
    }
    await idbStore.delete("images", id);
  },
  async listContacts(q, category, favoriteOnly) {
    let rows = await idbStore.getAll("contacts");
    const ql = (q || "").trim().toLowerCase();
    if (ql) {
      rows = rows.filter(
        (c) =>
          (c.name || "").toLowerCase().includes(ql) ||
          (c.phone || "").toLowerCase().includes(ql) ||
          (c.email || "").toLowerCase().includes(ql) ||
          (c.address || "").toLowerCase().includes(ql) ||
          (c.notes || "").toLowerCase().includes(ql)
      );
    }
    if (category && category !== "all") {
      rows = rows.filter((c) => (c.category || "").toLowerCase() === category.toLowerCase());
    }
    if (favoriteOnly) rows = rows.filter((c) => Boolean(c.favorite));
    rows.sort((a, b) => Number(b.favorite) - Number(a.favorite) || a.name.localeCompare(b.name));
    return rows;
  },
  async saveContact(editId, payload) {
    const now = new Date().toISOString();
    const existing = editId ? await idbStore.get("contacts", editId) : null;
    const record = {
      id: existing ? existing.id : makeId(),
      name: payload.name,
      phone: payload.phone || "",
      email: payload.email || "",
      address: payload.address || "",
      category: payload.category || "Personal",
      notes: payload.notes || "",
      favorite: Boolean(payload.favorite),
      created_at: existing ? existing.created_at : now,
      updated_at: now,
    };
    await idbStore.put("contacts", record);
    return record;
  },
  async deleteContact(id) {
    await idbStore.delete("contacts", id);
  },
  async importContacts(items) {
    let count = 0;
    for (const item of items) {
      if (item && String(item.name || "").trim()) {
        await this.saveContact("", item);
        count++;
      }
    }
    return count;
  },
};

// ---------- Stats, Theme & PWA Install ----------

async function refreshStats() {
  try {
    const data = OFFLINE_MODE
      ? await offlineBackend.getHealth()
      : await (await fetch("/api/health")).json();
    updateStatsUI(data.stats);
    if (data.lan_url) {
      state.lanUrl = data.lan_url;
      const box = document.getElementById("lan-url-box");
      const code = document.getElementById("lan-url-code");
      if (box && code) {
        code.textContent = data.lan_url;
        box.classList.remove("hidden");
      }
    }
  } catch (err) {
    console.error("Failed to fetch stats:", err);
  }
}

function updateStatsUI(stats) {
  if (!stats) return;
  document.getElementById("stat-images").textContent = stats.images_count;
  document.getElementById("stat-storage").textContent = formatBytes(stats.images_bytes);
  document.getElementById("stat-contacts").textContent = stats.contacts_count;
  document.getElementById("tab-count-images").textContent = stats.images_count;
  document.getElementById("tab-count-contacts").textContent = stats.contacts_count;
}

function initTheme() {
  const saved = localStorage.getItem("chaitu-vault-theme") || "dark";
  document.documentElement.setAttribute("data-theme", saved);
  document.getElementById("theme-toggle").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("chaitu-vault-theme", next);
    showToast(`Switched to ${next} mode`, next === "dark" ? "🌙" : "☀️");
  });
}

function initPwaAndDownloads() {
  if (!OFFLINE_MODE && "serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch((err) => {
      console.warn("Service worker registration skipped:", err);
    });
  }

  if (OFFLINE_MODE) {
    document.querySelectorAll(".server-only-opt").forEach((el) => el.classList.add("hidden"));
  }

  const quickBanner = document.getElementById("quick-install-banner");
  const quickInstallBtn = document.getElementById("quick-install-btn");
  const quickDismiss = document.getElementById("quick-install-dismiss");

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.deferredInstallPrompt = e;
    const statusText = document.getElementById("install-status-text");
    if (statusText) {
      statusText.textContent = "Ready to install! Click Install Now to add Chaitu Vault to your device.";
    }
    if (quickBanner && !sessionStorage.getItem("chaitu-install-dismissed")) {
      quickBanner.classList.remove("hidden");
    }
  });

  window.addEventListener("appinstalled", () => {
    state.deferredInstallPrompt = null;
    if (quickBanner) quickBanner.classList.add("hidden");
    confetti.launch(50);
    showToast("Chaitu Vault installed on your device!", "📲");
  });

  const modal = document.getElementById("download-modal");
  const openModal = () => modal.classList.remove("hidden");
  const closeModal = () => modal.classList.add("hidden");

  document.getElementById("open-downloads-btn").addEventListener("click", openModal);
  document.getElementById("download-modal-close").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => {
    if (e.target === modal) closeModal();
  });

  async function triggerInstall() {
    if (state.deferredInstallPrompt) {
      state.deferredInstallPrompt.prompt();
      const choice = await state.deferredInstallPrompt.userChoice;
      if (choice?.outcome === "accepted") {
        closeModal();
        if (quickBanner) quickBanner.classList.add("hidden");
      }
      state.deferredInstallPrompt = null;
    } else {
      openModal();
      showToast("Scan the QR code on your phone or follow the quick steps!", "📱");
    }
  }

  document.getElementById("open-install-btn").addEventListener("click", triggerInstall);
  document.getElementById("trigger-pwa-install-btn").addEventListener("click", triggerInstall);
  if (quickInstallBtn) quickInstallBtn.addEventListener("click", triggerInstall);
  if (quickDismiss) {
    quickDismiss.addEventListener("click", () => {
      if (quickBanner) quickBanner.classList.add("hidden");
      sessionStorage.setItem("chaitu-install-dismissed", "1");
    });
  }

  document.getElementById("copy-lan-url-btn").addEventListener("click", async () => {
    if (!state.lanUrl) return;
    try {
      await navigator.clipboard.writeText(state.lanUrl);
      showToast(`Copied mobile link: ${state.lanUrl}`, "📋");
    } catch {
      showToast(state.lanUrl, "📱");
    }
  });

  document.getElementById("modal-dl-images-btn").addEventListener("click", () => {
    document.getElementById("download-all-images-btn").click();
  });

  document.getElementById("modal-dl-vcf-btn").addEventListener("click", () => {
    exportContactsFormat("vcf");
  });
}

// ---------- Tabs ----------

function initTabs() {
  const tabBar = document.querySelector(".tab-bar");
  const buttons = document.querySelectorAll(".tab-btn");
  const panels = document.querySelectorAll(".tab-panel");

  function switchTab(tabName) {
    state.activeTab = tabName;
    tabBar.setAttribute("data-active", tabName);

    buttons.forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });

    panels.forEach((panel) => {
      panel.classList.toggle("active", panel.id === `panel-${tabName}`);
    });
  }

  tabBar.setAttribute("data-active", "images");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
}

// ---------- Images Vault ----------

async function loadImages() {
  if (OFFLINE_MODE) {
    state.images = await offlineBackend.listImages(
      state.imageQuery,
      state.imageCategory,
      state.imageFavOnly
    );
  } else {
    const params = new URLSearchParams();
    if (state.imageQuery) params.set("q", state.imageQuery);
    if (state.imageCategory !== "all") params.set("category", state.imageCategory);
    if (state.imageFavOnly) params.set("favorite", "true");

    const res = await fetch(`/api/images?${params.toString()}`);
    const data = await res.json();
    state.images = data.images || [];
  }
  renderImages();
}

function renderImages() {
  const grid = document.getElementById("images-grid");
  const empty = document.getElementById("images-empty");
  grid.innerHTML = "";

  if (state.images.length === 0) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  state.images.forEach((img, index) => {
    const card = document.createElement("article");
    card.className = "image-card";
    card.style.setProperty("--i", String(Math.min(index, 14)));

    const thumbWrap = document.createElement("div");
    thumbWrap.className = "image-thumb-wrap";
    thumbWrap.addEventListener("click", () => openLightbox(index));

    const imageEl = document.createElement("img");
    imageEl.src = img.view_url;
    imageEl.alt = img.title;
    imageEl.loading = "lazy";

    const badge = document.createElement("span");
    badge.className = "image-badge-top";
    badge.textContent = img.category;

    const favBtn = document.createElement("button");
    favBtn.className = `fav-toggle-btn ${img.favorite ? "is-fav" : ""}`;
    favBtn.title = img.favorite ? "Remove favorite" : "Mark favorite";
    favBtn.textContent = img.favorite ? "★" : "☆";
    favBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await toggleImageFavorite(img);
    });

    thumbWrap.append(imageEl, badge, favBtn);

    const body = document.createElement("div");
    body.className = "image-body";

    const title = document.createElement("h3");
    title.className = "image-title";
    title.textContent = img.title;

    const meta = document.createElement("div");
    meta.className = "image-meta";
    meta.innerHTML = `<span>${formatBytes(img.size_bytes)}</span><span>${formatDate(img.created_at)}</span>`;

    body.append(title, meta);

    if (img.notes) {
      const notes = document.createElement("p");
      notes.className = "image-notes";
      notes.textContent = img.notes;
      body.appendChild(notes);
    }

    const actions = document.createElement("div");
    actions.className = "image-actions";

    const dlBtn = document.createElement("a");
    dlBtn.className = "btn btn-primary";
    dlBtn.href = img.download_url;
    dlBtn.setAttribute("download", img.original_name);
    dlBtn.textContent = "⬇️ Redownload";

    const editBtn = document.createElement("button");
    editBtn.className = "btn btn-ghost btn-sm";
    editBtn.title = "Edit details";
    editBtn.textContent = "✏️";
    editBtn.addEventListener("click", () => openEditImageModal(img));

    const delBtn = document.createElement("button");
    delBtn.className = "btn btn-danger btn-sm";
    delBtn.title = "Delete image";
    delBtn.textContent = "🗑️";
    delBtn.addEventListener("click", () => deleteImage(img));

    actions.append(dlBtn, editBtn, delBtn);
    body.appendChild(actions);
    card.append(thumbWrap, body);
    grid.appendChild(card);
  });
}

async function uploadImageFiles(fileList) {
  const files = Array.from(fileList || []).filter(
    (f) =>
      f.type.startsWith("image/") ||
      /\.(png|jpe?g|gif|webp|svg|bmp|avif|ico|tiff?)$/i.test(f.name)
  );
  if (files.length === 0) {
    showToast("Please select valid image files.", "⚠️");
    return;
  }

  const titleInput = document.getElementById("img-title-input");
  const categoryInput = document.getElementById("img-category-input");
  const notesInput = document.getElementById("img-notes-input");

  const progressWrap = document.getElementById("upload-progress-wrap");
  const progressBar = document.getElementById("upload-progress-bar");
  const statusText = document.getElementById("upload-status-text");
  const percentText = document.getElementById("upload-percent-text");

  progressWrap.classList.remove("hidden");
  let savedCount = 0;

  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    const pct = Math.round(((i + 0.3) / files.length) * 100);
    progressBar.style.width = `${pct}%`;
    percentText.textContent = `${pct}%`;
    statusText.textContent = `Saving ${i + 1} of ${files.length}: ${file.name}`;

    const customTitle = files.length === 1 ? titleInput.value.trim() : "";

    if (OFFLINE_MODE) {
      await offlineBackend.createImage(file, {
        title: customTitle,
        category: categoryInput.value,
        notes: notesInput.value.trim(),
      });
      savedCount++;
    } else {
      const res = await fetch("/api/images", {
        method: "POST",
        headers: {
          "Content-Type": file.type || "application/octet-stream",
          "X-File-Name": encodeURIComponent(file.name),
          "X-Title": encodeURIComponent(customTitle),
          "X-Category": encodeURIComponent(categoryInput.value),
          "X-Notes": encodeURIComponent(notesInput.value.trim()),
        },
        body: file,
      });

      if (res.ok) {
        savedCount++;
      } else {
        const err = await res.json().catch(() => ({}));
        showToast(err.error || `Failed to save ${file.name}`, "❌");
      }
    }
  }

  progressBar.style.width = "100%";
  percentText.textContent = "100%";
  statusText.textContent = `Saved ${savedCount} image${savedCount === 1 ? "" : "s"}!`;

  setTimeout(() => {
    progressWrap.classList.add("hidden");
    progressBar.style.width = "0%";
  }, 900);

  if (savedCount > 0) {
    titleInput.value = "";
    notesInput.value = "";
    confetti.launch(45);
    showToast(`Saved ${savedCount} image${savedCount === 1 ? "" : "s"} to your vault!`, "🖼️");
    await Promise.all([loadImages(), refreshStats()]);
  }
}

async function toggleImageFavorite(img) {
  if (OFFLINE_MODE) {
    await offlineBackend.updateImage(img.id, { favorite: !img.favorite });
  } else {
    const res = await fetch(`/api/images/${img.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ favorite: !img.favorite }),
    });
    if (!res.ok) return;
  }
  await Promise.all([loadImages(), refreshStats()]);
  if (state.lightboxIndex >= 0 && state.images[state.lightboxIndex]?.id === img.id) {
    openLightbox(state.lightboxIndex);
  }
}

async function deleteImage(img) {
  if (!confirm(`Delete "${img.title}" from your vault?`)) return;
  if (OFFLINE_MODE) {
    await offlineBackend.deleteImage(img.id);
  } else {
    const res = await fetch(`/api/images/${img.id}`, { method: "DELETE" });
    if (!res.ok) return;
  }
  showToast(`Deleted "${img.title}"`, "🗑️");
  await Promise.all([loadImages(), refreshStats()]);
}

function initImageControls() {
  const dropZone = document.getElementById("drop-zone");
  const fileInput = document.getElementById("image-file-input");

  dropZone.addEventListener("click", () => fileInput.click());
  dropZone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files.length > 0) {
      uploadImageFiles(fileInput.files);
      fileInput.value = "";
    }
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropZone.classList.add("drag-over");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    dropZone.addEventListener(evt, (e) => {
      e.preventDefault();
      dropZone.classList.remove("drag-over");
    });
  });

  dropZone.addEventListener("drop", (e) => {
    if (e.dataTransfer?.files?.length) {
      uploadImageFiles(e.dataTransfer.files);
    }
  });

  document.getElementById("image-search-input").addEventListener("input", (e) => {
    state.imageQuery = e.target.value;
    loadImages();
  });

  document.getElementById("image-category-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    document.querySelectorAll("#image-category-chips .chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    state.imageCategory = chip.dataset.category;
    loadImages();
  });

  document.getElementById("image-fav-filter").addEventListener("click", (e) => {
    state.imageFavOnly = !state.imageFavOnly;
    e.currentTarget.setAttribute("aria-pressed", String(state.imageFavOnly));
    loadImages();
  });

  document.getElementById("download-all-images-btn").addEventListener("click", () => {
    if (state.images.length === 0) {
      showToast("Save some images first before downloading!", "📦");
      return;
    }
    if (OFFLINE_MODE) {
      showToast(`Redownloading ${state.images.length} saved image(s)...`, "⬇️");
      state.images.forEach((img, i) => {
        setTimeout(() => {
          const a = document.createElement("a");
          a.href = img.download_url;
          a.download = img.original_name;
          document.body.appendChild(a);
          a.click();
          a.remove();
        }, i * 200);
      });
      return;
    }
    showToast("Preparing your images ZIP download...", "📦");
    window.location.href = "/api/images/download-all";
  });
}

// ---------- Lightbox & Edit Image Modal ----------

function openLightbox(index) {
  if (index < 0 || index >= state.images.length) return;
  state.lightboxIndex = index;
  const img = state.images[index];

  document.getElementById("lightbox-img").src = img.view_url;
  document.getElementById("lightbox-img").alt = img.title;
  document.getElementById("lightbox-title").textContent = img.title;
  document.getElementById("lightbox-details").textContent = `${img.original_name} • ${formatBytes(img.size_bytes)} • ${img.category}`;
  document.getElementById("lightbox-notes").textContent = img.notes || "";
  document.getElementById("lightbox-download-btn").href = img.download_url;
  document.getElementById("lightbox-download-btn").setAttribute("download", img.original_name);
  document.getElementById("lightbox-fav-btn").textContent = img.favorite ? "★ Favorited" : "☆ Favorite";

  document.getElementById("lightbox").classList.remove("hidden");
}

function closeLightbox() {
  state.lightboxIndex = -1;
  document.getElementById("lightbox").classList.add("hidden");
}

function openEditImageModal(img) {
  document.getElementById("edit-image-id").value = img.id;
  document.getElementById("edit-image-title").value = img.title;
  document.getElementById("edit-image-category").value = img.category;
  document.getElementById("edit-image-notes").value = img.notes || "";
  document.getElementById("edit-image-modal").classList.remove("hidden");
}

function initModals() {
  document.getElementById("lightbox-close").addEventListener("click", closeLightbox);
  document.getElementById("lightbox").addEventListener("click", (e) => {
    if (e.target.id === "lightbox") closeLightbox();
  });

  document.getElementById("lightbox-prev").addEventListener("click", () => {
    if (state.images.length === 0) return;
    const prev = (state.lightboxIndex - 1 + state.images.length) % state.images.length;
    openLightbox(prev);
  });

  document.getElementById("lightbox-next").addEventListener("click", () => {
    if (state.images.length === 0) return;
    const next = (state.lightboxIndex + 1) % state.images.length;
    openLightbox(next);
  });

  document.getElementById("lightbox-fav-btn").addEventListener("click", () => {
    const img = state.images[state.lightboxIndex];
    if (img) toggleImageFavorite(img);
  });

  document.addEventListener("keydown", (e) => {
    if (state.lightboxIndex < 0) return;
    if (e.key === "Escape") closeLightbox();
    if (e.key === "ArrowLeft") document.getElementById("lightbox-prev").click();
    if (e.key === "ArrowRight") document.getElementById("lightbox-next").click();
  });

  document.getElementById("edit-image-close").addEventListener("click", () => {
    document.getElementById("edit-image-modal").classList.add("hidden");
  });

  document.getElementById("edit-image-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("edit-image-id").value;
    const payload = {
      title: document.getElementById("edit-image-title").value,
      category: document.getElementById("edit-image-category").value,
      notes: document.getElementById("edit-image-notes").value,
    };

    if (OFFLINE_MODE) {
      await offlineBackend.updateImage(id, payload);
    } else {
      const res = await fetch(`/api/images/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) return;
    }
    document.getElementById("edit-image-modal").classList.add("hidden");
    showToast("Updated image details!", "✏️");
    await loadImages();
  });
}

// ---------- Contacts (Write, Save & Redownload) ----------

async function loadContacts() {
  if (OFFLINE_MODE) {
    state.contacts = await offlineBackend.listContacts(
      state.contactQuery,
      state.contactCategory,
      state.contactFavOnly
    );
  } else {
    const params = new URLSearchParams();
    if (state.contactQuery) params.set("q", state.contactQuery);
    if (state.contactCategory !== "all") params.set("category", state.contactCategory);
    if (state.contactFavOnly) params.set("favorite", "true");

    const res = await fetch(`/api/contacts?${params.toString()}`);
    const data = await res.json();
    state.contacts = data.contacts || [];
  }
  renderContacts();
}

function renderContacts() {
  const grid = document.getElementById("contacts-grid");
  const empty = document.getElementById("contacts-empty");
  grid.innerHTML = "";

  if (state.contacts.length === 0) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");

  state.contacts.forEach((c, index) => {
    const card = document.createElement("article");
    card.className = "contact-card";
    card.style.setProperty("--i", String(Math.min(index, 14)));

    const [c1, c2] = gradientForName(c.name);
    const head = document.createElement("div");
    head.className = "contact-head";

    const avatar = document.createElement("div");
    avatar.className = "avatar-circle";
    avatar.style.setProperty("--c1", c1);
    avatar.style.setProperty("--c2", c2);
    avatar.textContent = getInitials(c.name);

    const titleWrap = document.createElement("div");
    titleWrap.className = "contact-title-wrap";
    const nameEl = document.createElement("h3");
    nameEl.className = "contact-name";
    nameEl.textContent = c.name;
    const catPill = document.createElement("span");
    catPill.className = "contact-cat-pill";
    catPill.textContent = c.category;
    titleWrap.append(nameEl, catPill);

    const starBtn = document.createElement("button");
    starBtn.className = "contact-star-btn";
    starBtn.title = c.favorite ? "Remove favorite" : "Mark favorite";
    starBtn.textContent = c.favorite ? "⭐" : "☆";
    starBtn.addEventListener("click", () => toggleContactFavorite(c));

    head.append(avatar, titleWrap, starBtn);
    card.appendChild(head);

    const details = document.createElement("div");
    details.className = "contact-details";

    if (c.phone) details.appendChild(makeCopyLine("📞", c.phone));
    if (c.email) details.appendChild(makeCopyLine("✉️", c.email));
    if (c.address) details.appendChild(makeCopyLine("📍", c.address));
    if (details.children.length > 0) card.appendChild(details);

    if (c.notes) {
      const note = document.createElement("p");
      note.className = "contact-note";
      note.textContent = c.notes;
      card.appendChild(note);
    }

    const actions = document.createElement("div");
    actions.className = "contact-actions";

    const vcardLink = document.createElement("a");
    vcardLink.className = "btn btn-primary btn-sm";
    vcardLink.textContent = "⬇️ Redownload .VCF";
    if (OFFLINE_MODE) {
      vcardLink.href = "#";
      vcardLink.addEventListener("click", (e) => {
        e.preventDefault();
        downloadBlob(
          new Blob([contactToVcard(c)], { type: "text/vcard;charset=utf-8" }),
          `${c.name}.vcf`
        );
      });
    } else {
      vcardLink.href = c.vcard_url;
      vcardLink.setAttribute("download", `${c.name}.vcf`);
    }

    const editBtn = document.createElement("button");
    editBtn.className = "btn btn-ghost btn-sm";
    editBtn.title = "Edit contact";
    editBtn.textContent = "✏️";
    editBtn.addEventListener("click", () => startEditContact(c));

    const delBtn = document.createElement("button");
    delBtn.className = "btn btn-danger btn-sm";
    delBtn.title = "Delete contact";
    delBtn.textContent = "🗑️";
    delBtn.addEventListener("click", () => deleteContact(c));

    actions.append(vcardLink, editBtn, delBtn);
    card.appendChild(actions);
    grid.appendChild(card);
  });
}

function makeCopyLine(icon, value) {
  const line = document.createElement("div");
  line.className = "contact-line";
  const textSpan = document.createElement("span");
  textSpan.className = "contact-line-text";
  textSpan.textContent = `${icon} ${value}`;

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "copy-mini-btn";
  copyBtn.textContent = "Copy";
  copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(value);
      copyBtn.textContent = "Copied!";
      setTimeout(() => {
        copyBtn.textContent = "Copy";
      }, 1500);
    } catch {
      showToast(value, icon);
    }
  });

  line.append(textSpan, copyBtn);
  return line;
}

function startEditContact(contact) {
  document.getElementById("contact-edit-id").value = contact.id;
  document.getElementById("contact-name").value = contact.name;
  document.getElementById("contact-phone").value = contact.phone || "";
  document.getElementById("contact-email").value = contact.email || "";
  document.getElementById("contact-address").value = contact.address || "";
  document.getElementById("contact-category").value = contact.category || "Personal";
  document.getElementById("contact-notes").value = contact.notes || "";
  document.getElementById("contact-favorite").checked = Boolean(contact.favorite);

  document.getElementById("contact-form-title").textContent = "✏️ Edit Contact";
  document.getElementById("contact-form-subtitle").textContent = `Updating "${contact.name}"`;
  document.getElementById("contact-save-label").textContent = "Update Contact";
  document.getElementById("contact-cancel-btn").classList.remove("hidden");
  document.getElementById("contact-name").focus();
}

function resetContactForm() {
  document.getElementById("contact-form").reset();
  document.getElementById("contact-edit-id").value = "";
  document.getElementById("contact-form-title").textContent = "✍️ Write & Save Contact";
  document.getElementById("contact-form-subtitle").textContent = "Type contact details below and save them to your list.";
  document.getElementById("contact-save-label").textContent = "Save Contact";
  document.getElementById("contact-cancel-btn").classList.add("hidden");
}

async function toggleContactFavorite(contact) {
  if (OFFLINE_MODE) {
    await offlineBackend.saveContact(contact.id, { ...contact, favorite: !contact.favorite });
  } else {
    const res = await fetch(`/api/contacts/${contact.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ favorite: !contact.favorite }),
    });
    if (!res.ok) return;
  }
  await Promise.all([loadContacts(), refreshStats()]);
}

async function deleteContact(contact) {
  if (!confirm(`Delete contact "${contact.name}"?`)) return;
  if (OFFLINE_MODE) {
    await offlineBackend.deleteContact(contact.id);
  } else {
    const res = await fetch(`/api/contacts/${contact.id}`, { method: "DELETE" });
    if (!res.ok) return;
  }
  if (document.getElementById("contact-edit-id").value === contact.id) {
    resetContactForm();
  }
  showToast(`Deleted "${contact.name}"`, "🗑️");
  await Promise.all([loadContacts(), refreshStats()]);
}

async function exportContactsFormat(fmt) {
  if (!OFFLINE_MODE) {
    window.location.href = `/api/contacts/export?format=${fmt}`;
    return;
  }
  const list = await offlineBackend.listContacts("", "all", false);
  if (fmt === "vcf") {
    const text = list.map(contactToVcard).join("");
    downloadBlob(new Blob([text], { type: "text/vcard;charset=utf-8" }), "contacts.vcf");
  } else if (fmt === "csv") {
    const esc = (v) => `"${String(v || "").replace(/"/g, '""')}"`;
    const rows = [
      ["Name", "Phone", "Email", "Address", "Category", "Notes", "Favorite"],
      ...list.map((c) => [c.name, c.phone, c.email, c.address, c.category, c.notes, c.favorite ? "Yes" : "No"]),
    ];
    const csv = "\uFEFF" + rows.map((r) => r.map(esc).join(",")).join("\r\n");
    downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8" }), "contacts.csv");
  } else if (fmt === "json") {
    const json = JSON.stringify({ contacts: list }, null, 2);
    downloadBlob(new Blob([json], { type: "application/json;charset=utf-8" }), "contacts.json");
  }
}

function initContactControls() {
  document.getElementById("contact-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = document.getElementById("contact-name").value.trim();
    if (!name) {
      showToast("Please write the contact's full name first.", "⚠️");
      document.getElementById("contact-name").focus();
      return;
    }

    const editId = document.getElementById("contact-edit-id").value;
    const payload = {
      name,
      phone: document.getElementById("contact-phone").value.trim(),
      email: document.getElementById("contact-email").value.trim(),
      address: document.getElementById("contact-address").value.trim(),
      category: document.getElementById("contact-category").value,
      notes: document.getElementById("contact-notes").value.trim(),
      favorite: document.getElementById("contact-favorite").checked,
    };

    if (OFFLINE_MODE) {
      await offlineBackend.saveContact(editId, payload);
    } else {
      const url = editId ? `/api/contacts/${editId}` : "/api/contacts";
      const method = editId ? "PUT" : "POST";
      const res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        showToast(err.error || "Could not save contact.", "❌");
        return;
      }
    }

    confetti.launch(editId ? 20 : 38);
    showToast(editId ? `Updated "${name}"!` : `Saved "${name}" to contacts!`, "📇");
    resetContactForm();
    await Promise.all([loadContacts(), refreshStats()]);
  });

  document.getElementById("contact-cancel-btn").addEventListener("click", resetContactForm);

  document.getElementById("contact-search-input").addEventListener("input", (e) => {
    state.contactQuery = e.target.value;
    loadContacts();
  });

  document.getElementById("contact-category-chips").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    document.querySelectorAll("#contact-category-chips .chip").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    state.contactCategory = chip.dataset.category;
    loadContacts();
  });

  document.getElementById("contact-fav-filter").addEventListener("click", (e) => {
    state.contactFavOnly = !state.contactFavOnly;
    e.currentTarget.setAttribute("aria-pressed", String(state.contactFavOnly));
    loadContacts();
  });

  if (OFFLINE_MODE) {
    ["vcf", "csv", "json"].forEach((fmt) => {
      const btn = document.getElementById(`export-${fmt}-btn`);
      if (btn) {
        btn.addEventListener("click", (e) => {
          e.preventDefault();
          exportContactsFormat(fmt);
        });
      }
    });
  }

  const importInput = document.getElementById("import-contacts-input");
  document.getElementById("import-contacts-btn").addEventListener("click", () => importInput.click());
  importInput.addEventListener("change", async () => {
    const file = importInput.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const parsed = JSON.parse(text);
      const list = Array.isArray(parsed) ? parsed : parsed.contacts;
      if (!Array.isArray(list)) throw new Error("Invalid list");

      let count = 0;
      if (OFFLINE_MODE) {
        count = await offlineBackend.importContacts(list);
      } else {
        const res = await fetch("/api/contacts/import", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ contacts: list }),
        });
        const data = await res.json();
        if (!res.ok) {
          showToast(data.error || "Import failed", "❌");
          return;
        }
        count = data.imported_count;
      }
      confetti.launch(40);
      showToast(`Restored ${count} contacts!`, "📥");
      await Promise.all([loadContacts(), refreshStats()]);
    } catch {
      showToast("Invalid JSON backup file.", "❌");
    } finally {
      importInput.value = "";
    }
  });
}

// ---------- Boot ----------

document.addEventListener("DOMContentLoaded", async () => {
  initTheme();
  initTabs();
  initPwaAndDownloads();
  initImageControls();
  initModals();
  initContactControls();

  await Promise.all([refreshStats(), loadImages(), loadContacts()]);
});
