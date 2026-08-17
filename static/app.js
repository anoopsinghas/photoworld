// Tab switching
const tabs = document.querySelectorAll("nav button");
tabs.forEach(b => b.addEventListener("click", () => {
  tabs.forEach(x => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
  document.getElementById("tab-" + b.dataset.tab).classList.add("active");
  if (b.dataset.tab === "gallery") loadGallery(true);
  if (b.dataset.tab === "duplicates") loadDuplicates();
}));

document.getElementById("signout").addEventListener("click", async () => {
  await fetch("/logout", { method: "POST" });
  location.href = "/";
});

function humanBytes(n) {
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
  if (n < 1024 * 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + " MB";
  return (n / (1024 * 1024 * 1024)).toFixed(2) + " GB";
}

// --- sync-status badge (polls /api/uploads/pending) ---
const badge = document.getElementById("sync-badge");
async function refreshBadge() {
  try {
    const r = await fetch("/api/uploads/pending");
    if (!r.ok) return;
    const { count } = await r.json();
    badge.textContent = count > 0 ? `Syncing ${count}…` : "Synced";
  } catch { /* ignore */ }
}
refreshBadge();
setInterval(refreshBadge, 5000);

// --- gallery ---
let galleryCursor = null;
let galleryDone = false;
const galleryEl = document.getElementById("gallery");
const loadMoreBtn = document.getElementById("load-more");
const galleryEmpty = document.getElementById("gallery-empty");

async function loadGallery(reset) {
  if (reset) {
    galleryEl.innerHTML = "";
    galleryCursor = null;
    galleryDone = false;
  }
  if (galleryDone) return;
  const params = new URLSearchParams();
  if (galleryCursor) params.set("cursor", galleryCursor);
  params.set("limit", "60");
  const r = await fetch("/api/photos?" + params);
  if (r.status === 401) { location.href = "/"; return; }
  if (!r.ok) return;
  const data = await r.json();
  for (const p of data.photos) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "thumb";
    btn.title = p.rel_path;
    btn.addEventListener("click", () => openLightbox(p.par_url, p.original_filename));
    const img = document.createElement("img");
    img.loading = "lazy"; img.src = p.par_url; img.alt = p.original_filename;
    btn.appendChild(img);
    galleryEl.appendChild(btn);
  }
  galleryCursor = data.next_cursor;
  galleryDone = !galleryCursor;
  loadMoreBtn.hidden = galleryDone;
  galleryEmpty.hidden = galleryEl.children.length > 0;
}
loadMoreBtn.addEventListener("click", () => loadGallery(false));
loadGallery(true);

// --- lightbox ---
const lightbox = document.getElementById("lightbox");
const lightboxImg = document.getElementById("lightbox-img");
function openLightbox(url, alt) {
  lightboxImg.src = url;
  lightboxImg.alt = alt || "";
  lightbox.hidden = false;
  document.body.style.overflow = "hidden";
}
function closeLightbox() {
  lightbox.hidden = true;
  lightboxImg.src = "";
  document.body.style.overflow = "";
}
lightbox.addEventListener("click", (e) => {
  // Click outside the image (or on the close button) dismisses.
  if (e.target === lightbox || e.target.id === "lightbox-close") closeLightbox();
});
document.addEventListener("keydown", (e) => {
  if (!lightbox.hidden && e.key === "Escape") closeLightbox();
});

// --- duplicates ---
document.getElementById("refresh-dups").addEventListener("click", loadDuplicates);

async function loadDuplicates() {
  const r = await fetch("/api/duplicates");
  if (r.status === 401) { location.href = "/"; return; }
  if (!r.ok) return;
  const data = await r.json();
  renderGroups(document.getElementById("dup-exact"), data.exact,
    g => `SHA ${g.key.slice(0, 10)}…`);
  renderGroups(document.getElementById("dup-suspected"), data.suspected,
    g => `${g.filename} · ${humanBytes(g.size)}`);
}

function renderGroups(container, groups, titleFn) {
  container.innerHTML = "";
  if (!groups.length) {
    const p = document.createElement("p");
    p.className = "muted"; p.textContent = "None.";
    container.appendChild(p);
    return;
  }
  for (const g of groups) {
    const card = document.createElement("div");
    card.className = "dup-group";
    const heading = document.createElement("h3");
    heading.textContent = titleFn(g);
    card.appendChild(heading);
    const grid = document.createElement("div");
    grid.className = "dup-photos";
    const keeperName = "keeper-" + Math.random().toString(36).slice(2);
    g.photos.forEach((p, i) => {
      const d = document.createElement("div");
      d.className = "dup-photo" + (i === 0 ? " keeper" : "");
      d.dataset.photoId = p.id;
      d.innerHTML = `
        <img loading="lazy" src="${p.par_url}" alt="">
        <label>
          <input type="radio" name="${keeperName}" ${i === 0 ? "checked" : ""}>
          ${p.original_filename}<br>
          <span class="muted">${p.rel_path}</span>
        </label>`;
      d.querySelector("input").addEventListener("change", () => {
        grid.querySelectorAll(".dup-photo").forEach(el => el.classList.remove("keeper"));
        d.classList.add("keeper");
      });
      grid.appendChild(d);
    });
    card.appendChild(grid);
    const actions = document.createElement("div");
    actions.className = "dup-actions";
    const del = document.createElement("button");
    del.className = "btn";
    del.textContent = "Delete others";
    del.addEventListener("click", async () => {
      const keeper = grid.querySelector(".dup-photo.keeper");
      const keeperId = Number(keeper.dataset.photoId);
      const toDelete = [...grid.querySelectorAll(".dup-photo")]
        .map(el => Number(el.dataset.photoId))
        .filter(id => id !== keeperId);
      if (!confirm("Delete " + toDelete.length + " photos?")) return;
      del.disabled = true;
      for (const id of toDelete) {
        await fetch("/api/photos/" + id, { method: "DELETE" });
      }
      card.remove();
    });
    actions.appendChild(del);
    card.appendChild(actions);
    container.appendChild(card);
  }
}
