const STATUS_RU = {
  watching: "Смотрю",
  completed: "Просмотрено",
  planned: "В планах",
  dropped: "Отложено",
};

const VALID_TABS = ["library", "catalog", "recommendations", "diary"];
const BANNER_IDS = new Set([9253, 101348, 120377, 154587, 171018]);

const state = {
  tab: "library",
  status: "",
  genre: "",
  q: "",
  view: "grid",
  allItems: [],
  fullItems: [],
  libraryIds: new Set(),
  catalogCache: [],
  editingId: null,
  randomPick: null,
};

let searchTimer = null;

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function showError(message) {
  const el = document.getElementById("global-error");
  if (!message) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = message;
  el.classList.remove("hidden");
}

async function apiFetch(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    data = null;
  }
  if (!res.ok) {
    throw new Error((data && data.error) || `Ошибка запроса (${res.status})`);
  }
  return data;
}

function coverMarkup(item, cls = "") {
  const title = item.title_ru || item.title || "?";
  const initials = title.trim().slice(0, 2).toUpperCase();
  const bg = item.accent || "#5A6070";
  const fallbackCls = cls.includes("mini-rec-cover")
    ? "cover-fallback sm"
    : cls.includes("list-cover")
      ? "cover-fallback list"
      : "cover-fallback";
  if (item.cover) {
    return `<img class="${escapeHtml(cls)}" src="${escapeHtml(item.cover)}" alt="${escapeHtml(title)}" onerror="this.outerHTML='<div class=&quot;${fallbackCls}&quot; style=&quot;background:${escapeHtml(bg)}&quot;>${escapeHtml(initials)}</div>'" />`;
  }
  return `<div class="${fallbackCls}" style="background:${escapeHtml(bg)}">${escapeHtml(initials)}</div>`;
}

function getResolvedTheme() {
  return document.documentElement.getAttribute("data-theme") || "paper";
}

function applyTheme(mode) {
  let resolved = mode || "paper";
  if (resolved === "light") resolved = "paper";
  if (resolved === "dark") resolved = "night";
  if (resolved !== "paper" && resolved !== "night") resolved = "paper";
  document.documentElement.setAttribute("data-theme", resolved);
  const toggleBtn = document.getElementById("btn-theme-toggle");
  if (toggleBtn) {
    toggleBtn.title = resolved === "night" ? "Светлая тема" : "Тёмная тема";
    toggleBtn.setAttribute(
      "aria-label",
      resolved === "night" ? "Включить светлую тему" : "Включить тёмную тему"
    );
  }
}

function toggleTheme() {
  const next = getResolvedTheme() === "night" ? "paper" : "night";
  applyTheme(next);
  try {
    localStorage.setItem("shiori_theme_pref", next);
  } catch (_) {}
}

function sortLibraryItems(items) {
  const order = { watching: 0, completed: 1, planned: 2, dropped: 3 };
  return [...items].sort((a, b) => {
    const oa = order[a.status] ?? 9;
    const ob = order[b.status] ?? 9;
    if (oa !== ob) return oa - ob;
    return (b.user_score || 0) - (a.user_score || 0);
  });
}

function renderSpotlight(fullItems) {
  const host = document.getElementById("hero-spotlight");
  if (!fullItems.length) {
    host.removeAttribute("data-open-id");
    host.innerHTML = `
      <div class="spotlight-empty">
        <h1>Коллекция пока пуста</h1>
        <p>Добавьте любимые тайтлы из каталога, чтобы отслеживать серии и получать подборки.</p>
      </div>`;
    return;
  }

  const watching = fullItems
    .filter((x) => x.status === "watching")
    .sort((a, b) => (b.user_score || 0) - (a.user_score || 0));
  const pick = watching[0] || sortLibraryItems(fullItems)[0];
  const eps = pick.episodes || 12;
  const prog = pick.progress || 0;
  const pct = Math.min(100, Math.round((prog / Math.max(1, eps)) * 100));
  const isDone = pick.status === "completed" || prog >= eps;
  const score = pick.user_score ? pick.user_score.toFixed(1) : "—";
  const genres = (pick.genres || []).slice(0, 3).join(", ");
  const romaji = pick.romaji && pick.romaji !== (pick.title_ru || pick.title) ? pick.romaji : "";
  const subParts = [romaji, genres].filter(Boolean).join(" · ");
  const statusCls = pick.status === "completed" ? "is-done" : pick.status === "planned" ? "is-planned" : "";
  const numericId = Number(pick.anilist_id || pick._id);
  const backdropUrl = BANNER_IDS.has(numericId)
    ? `/static/posters/banner_${numericId}.jpg`
    : pick.cover || "";

  host.dataset.openId = String(pick._id);
  host.innerHTML = `
    ${backdropUrl ? `<img class="spotlight-backdrop" src="${escapeHtml(backdropUrl)}" alt="" aria-hidden="true" />` : ""}
    <div class="spotlight-scrim" aria-hidden="true"></div>
    <div class="spotlight-poster-wrap">
      ${coverMarkup(pick)}
      <span class="spotlight-score-pill">
        <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.5l2.3 4.7 5.2.7-3.8 3.6.9 5.2L10 14.3l-4.6 2.4.9-5.2-3.8-3.6 5.2-.7z"/></svg>
        ${escapeHtml(score)}
      </span>
    </div>
    <div class="spotlight-body">
      <div>
        <div class="spotlight-meta-row">
          <span class="spotlight-status-pill ${statusCls}">${escapeHtml(STATUS_RU[pick.status] || pick.status)}</span>
          <span class="spotlight-studio">${escapeHtml(pick.studio || "—")} · ${escapeHtml(pick.year || "")}</span>
        </div>
        <h1 class="spotlight-title">${escapeHtml(pick.title_ru || pick.title)}</h1>
        ${subParts ? `<p class="spotlight-sub">${escapeHtml(subParts)}</p>` : ""}
      </div>
      <div class="spotlight-progress-row">
        <div class="spotlight-progress">
          <div class="spotlight-progress-top">
            <span>Прогресс</span>
            <b>${prog} / ${eps} сер.</b>
          </div>
          <div class="spotlight-track"><i class="${isDone ? "done" : ""}" style="width:${pct}%"></i></div>
        </div>
        <button type="button" class="spotlight-plus" title="Отметить +1 серию" data-inc-id="${escapeHtml(pick._id)}" ${isDone ? "disabled" : ""}>+1</button>
      </div>
    </div>`;
}

function renderLibrary(items, fullItems, analytics) {
  document.getElementById("cnt-all").textContent = analytics.total_titles;
  document.getElementById("cnt-watching").textContent = analytics.watching;
  document.getElementById("cnt-completed").textContent = analytics.completed;
  document.getElementById("cnt-planned").textContent = analytics.planned;

  const avg = typeof analytics.avg_score === "number" ? analytics.avg_score.toFixed(2) : "—";
  document.getElementById("library-summary").textContent =
    `${analytics.total_titles} тайтлов · ★ ${avg}`;

  const chip = document.getElementById("active-genre-chip");
  chip.classList.toggle("hidden", !state.genre);
  document.getElementById("active-genre-name").textContent = state.genre;

  renderSpotlight(fullItems);

  const sorted = sortLibraryItems(items);
  const listEl = document.getElementById("library-list");
  listEl.classList.toggle("grid-mode", state.view === "grid");

  if (sorted.length === 0) {
    listEl.innerHTML = `<div class="empty-state">По текущему фильтру записей не найдено.</div>`;
  } else if (state.view === "grid") {
    listEl.innerHTML = sorted
      .map((item) => {
        const eps = item.episodes || 12;
        const prog = item.progress || 0;
        const pct = Math.min(100, Math.round((prog / Math.max(1, eps)) * 100));
        const score = item.user_score ? item.user_score.toFixed(1) : "—";
        const genres = (item.genres || []).slice(0, 3).join(", ");
        const romaji = item.romaji && item.romaji !== (item.title_ru || item.title) ? item.romaji : "";
        const isDone = item.status === "completed" || prog >= eps;
        return `
          <article class="bento-anime-card" data-open-id="${escapeHtml(item._id)}">
            <div class="card-poster-wrap">
              ${coverMarkup(item)}
              <span class="poster-score">${escapeHtml(score)}</span>
            </div>
            <div class="card-info">
              <div>
                <div class="card-meta-top">${escapeHtml(item.studio || "—")} · ${escapeHtml(item.year || "")}</div>
                <h3 class="card-title">${escapeHtml(item.title_ru || item.title)}</h3>
                ${romaji ? `<p class="card-romaji">${escapeHtml(romaji)}</p>` : ""}
                ${genres ? `<p class="card-genres">${escapeHtml(genres)}</p>` : ""}
              </div>
              <div class="card-progress-row">
                <div class="card-progress">
                  <span class="card-ep-label ${isDone ? "is-done" : ""}">${prog} / ${eps} сер.</span>
                  <div class="progress-track"><i class="${isDone ? "bar-success" : "bar-primary"}" style="width:${pct}%"></i></div>
                </div>
                <button type="button" class="plus-btn" title="Отметить +1 серию" data-inc-id="${escapeHtml(item._id)}" ${isDone ? "disabled" : ""}>+1</button>
              </div>
            </div>
          </article>`;
      })
      .join("");
  } else {
    listEl.innerHTML = sorted
      .map((item) => {
        const eps = item.episodes || 12;
        const prog = item.progress || 0;
        const pct = Math.min(100, Math.round((prog / Math.max(1, eps)) * 100));
        const score = item.user_score ? item.user_score.toFixed(1) : "—";
        const genres = (item.genres || []).slice(0, 3).join(", ");
        const romaji = item.romaji && item.romaji !== (item.title_ru || item.title) ? item.romaji : "";
        const sub = [romaji, `${item.studio || "—"} · ${item.year || ""}`, genres].filter(Boolean).join(" · ");
        const isDone = item.status === "completed" || prog >= eps;
        return `
          <div class="list-row" data-open-id="${escapeHtml(item._id)}">
            ${coverMarkup(item, "list-cover")}
            <div class="row-info">
              <div class="title-line">
                <span class="title">${escapeHtml(item.title_ru || item.title)}</span>
                <span class="status-label status-${escapeHtml(item.status)}">${escapeHtml(STATUS_RU[item.status] || item.status)}</span>
              </div>
              <div class="subtitle">${escapeHtml(sub)}</div>
            </div>
            <div class="card-progress-row">
              <div class="card-progress">
                <span class="card-ep-label ${isDone ? "is-done" : ""}">${prog} / ${eps} сер.</span>
                <div class="progress-track"><i class="${isDone ? "bar-success" : "bar-primary"}" style="width:${pct}%"></i></div>
              </div>
              <button type="button" class="plus-btn" title="Отметить +1 серию" data-inc-id="${escapeHtml(item._id)}" ${isDone ? "disabled" : ""}>+1</button>
            </div>
            <div class="score-col">${escapeHtml(score)}<span>оценка</span></div>
          </div>`;
      })
      .join("");
  }

  const gEl = document.getElementById("genre-bars");
  const topGenres = (analytics.top_genres || []).slice(0, 4);
  gEl.innerHTML = topGenres.length
    ? topGenres
        .map(
          (g, idx) => `
          <button type="button" class="genre-tile ${state.genre === g.genre ? "selected" : ""}" data-genre="${escapeHtml(g.genre)}">
            <span class="genre-top">
              <span class="genre-name">${escapeHtml(g.genre)}</span>
              <span class="genre-pct ${idx === 0 ? "is-top" : ""}">${g.affinity}%</span>
            </span>
            <span class="progress-track"><i class="${idx === 0 ? "bar-primary" : "bar-secondary"}" style="width:${g.affinity}%"></i></span>
          </button>`
        )
        .join("")
    : `<p class="muted-small">Недостаточно данных</p>`;

  const noted = sortLibraryItems(fullItems).filter((x) => x.note);
  document.getElementById("diary-meta").textContent = noted.length
    ? `${noted.length} записей с личными заметками`
    : "Пока нет тайтлов с заметками — откройте любой тайтл в библиотеке";
  const diaryEl = document.getElementById("diary-list");
  diaryEl.innerHTML = noted.length
    ? noted
        .map(
          (x) => `
          <article class="diary-card" data-open-id="${escapeHtml(x._id)}">
            ${coverMarkup(x, "list-cover")}
            <div class="row-info" style="flex:1">
              <div class="title-line" style="justify-content:space-between">
                <span class="title">${escapeHtml(x.title_ru || x.title)}</span>
                <strong class="num-tab">${x.user_score ? x.user_score.toFixed(1) : "—"}</strong>
              </div>
              <div class="subtitle">${escapeHtml(x.studio || "—")} · ${escapeHtml(x.year || "")} · ${escapeHtml(STATUS_RU[x.status] || x.status)}</div>
              <div class="diary-quote">${escapeHtml(x.note)}</div>
            </div>
          </article>`
        )
        .join("")
    : `<div class="empty-state">Заметок пока нет.</div>`;
}

function renderRecommendations(recData) {
  const items = recData.items || [];
  const mini = document.getElementById("mini-recs");
  mini.innerHTML = items.length
    ? items
        .slice(0, 3)
        .map(
          (r) => `
          <div class="mini-rec">
            ${coverMarkup(r, "mini-rec-cover")}
            <div class="mini-rec-info">
              <span class="mini-rec-title">${escapeHtml(r.title_ru || r.title)}</span>
              <span class="mini-rec-match">${r.match_pct}%</span>
            </div>
            <button type="button" class="mini-add-btn" title="Добавить в планы" aria-label="Добавить ${escapeHtml(r.title_ru || r.title)} в планы" data-add-id="${escapeHtml(r.anilist_id)}">+</button>
          </div>`
        )
        .join("")
    : `<p class="muted-small">Все доступные тайтлы уже в библиотеке.</p>`;

  const full = document.getElementById("recs-grid");
  full.innerHTML = items.length
    ? items
        .map(
          (r) => `
          <article class="cat-card">
            ${coverMarkup(r, "cat-poster")}
            <div class="cat-body">
              <div>
                <h3 class="cat-title">${escapeHtml(r.title_ru || r.title)}</h3>
                <div class="cat-meta">${escapeHtml(r.studio || "—")} · ${escapeHtml(r.year || "")} · ${escapeHtml(r.episodes)} сер.</div>
                <div class="cat-reason">${escapeHtml(r.reason)}</div>
              </div>
              <div class="cat-foot">
                <span class="match-text">${r.match_pct}% совпадения</span>
                <button type="button" class="btn-outline" data-add-id="${escapeHtml(r.anilist_id)}">+ В планы</button>
              </div>
            </div>
          </article>`
        )
        .join("")
    : `<div class="empty-state">Все тайтлы из каталога уже добавлены.</div>`;
}

async function loadCatalog(q = "") {
  try {
    showError("");
    const res = await apiFetch(`/api/v1/catalog?q=${encodeURIComponent(q)}`);
    const items = res.items || [];
    if (!q) state.catalogCache = items;
    document.getElementById("catalog-meta").textContent = q
      ? `Найдено ${items.length} по запросу «${q}»`
      : `${items.length} тайтлов в каталоге`;
    const grid = document.getElementById("catalog-grid");
    grid.innerHTML = items.length
      ? items
          .map((c) => {
            const inLib = state.libraryIds.has(String(c.anilist_id));
            return `
              <article class="cat-card">
                ${coverMarkup(c, "cat-poster")}
                <div class="cat-body">
                  <div>
                    <h3 class="cat-title">${escapeHtml(c.title_ru || c.title)}</h3>
                    <div class="cat-meta">${escapeHtml(c.studio || "—")} · ${escapeHtml(c.year || "")} · ${escapeHtml(c.episodes)} сер.</div>
                    <div class="card-genres">${escapeHtml((c.genres || []).slice(0, 2).join(", "))}</div>
                  </div>
                  <div class="cat-foot">
                    <span class="cat-rating">${escapeHtml(c.anilist_score)} / 10</span>
                    ${
                      inLib
                        ? `<span class="in-lib-badge">В библиотеке</span>`
                        : `<button type="button" class="btn-outline" data-add-id="${escapeHtml(c.anilist_id)}">+ В список</button>`
                    }
                  </div>
                </div>
              </article>`;
          })
          .join("")
      : `<div class="empty-state">По запросу ничего не найдено.</div>`;
  } catch (err) {
    showError(err.message);
  }
}

async function refreshAll() {
  try {
    showError("");
    const qs = new URLSearchParams();
    if (state.status) qs.set("status", state.status);
    if (state.genre) qs.set("genre", state.genre);
    if (state.q) qs.set("q", state.q);

    const [allLib, filteredLib, analytics, recs] = await Promise.all([
      apiFetch("/api/v1/library"),
      qs.toString() ? apiFetch(`/api/v1/library?${qs.toString()}`) : Promise.resolve(null),
      apiFetch("/api/v1/analytics"),
      apiFetch("/api/v1/recommendations?limit=6"),
    ]);

    const fullItems = allLib.items || [];
    state.fullItems = fullItems;
    state.libraryIds = new Set(fullItems.map((x) => String(x.anilist_id || x._id)));
    state.allItems = filteredLib ? (filteredLib.items || []) : fullItems;

    renderLibrary(state.allItems, state.fullItems, analytics);
    renderRecommendations(recs);
    if (state.tab === "catalog") await loadCatalog(state.q);
  } catch (err) {
    showError(err.message);
  }
}

function switchTab(tab) {
  if (!VALID_TABS.includes(tab)) tab = "library";
  state.tab = tab;
  document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  VALID_TABS.forEach((t) => {
    document.getElementById(`tab-${t}`).classList.toggle("hidden", t !== tab);
  });
  if (tab === "catalog") loadCatalog(state.q);
}

async function incProgress(id) {
  try {
    await apiFetch(`/api/v1/library/${encodeURIComponent(id)}/progress`, {
      method: "POST",
      body: JSON.stringify({ delta: 1 }),
    });
    await refreshAll();
  } catch (err) {
    showError(err.message);
  }
}

async function addFromCatalog(anilistId) {
  try {
    await apiFetch("/api/v1/library", {
      method: "POST",
      body: JSON.stringify({ anilist_id: Number(anilistId), status: "planned", progress: 0 }),
    });
    await refreshAll();
  } catch (err) {
    showError(err.message);
  }
}

function openEditModal(id) {
  const item =
    state.allItems.find((x) => String(x._id) === String(id)) ||
    state.fullItems.find((x) => String(x._id) === String(id));
  if (!item) return;
  state.editingId = item._id;
  document.getElementById("m-title").textContent = item.title_ru || item.title;
  document.getElementById("m-status").value = item.status || "planned";
  document.getElementById("m-progress").value = item.progress || 0;
  document.getElementById("m-progress").max = item.episodes || 999;
  document.getElementById("m-score").value = item.user_score ?? "";
  document.getElementById("m-note").value = item.note || "";
  document.getElementById("edit-modal").classList.remove("hidden");
  document.getElementById("m-status").focus();
}

function closeEditModal() {
  state.editingId = null;
  document.getElementById("edit-modal").classList.add("hidden");
}

async function openRandomAnime() {
  try {
    if (state.catalogCache.length === 0) {
      const res = await apiFetch("/api/v1/catalog");
      state.catalogCache = res.items || [];
    }
    if (state.catalogCache.length === 0) return;
    const pool = state.catalogCache.filter((c) => !state.libraryIds.has(String(c.anilist_id)));
    const source = pool.length > 0 ? pool : state.catalogCache;
    const pick = source[Math.floor(Math.random() * source.length)];
    state.randomPick = pick;
    document.getElementById("r-title").textContent = pick.title_ru || pick.title;
    document.getElementById("r-cover").src = pick.cover || "";
    document.getElementById("r-cover").alt = pick.title_ru || pick.title;
    document.getElementById("r-meta").textContent = `${pick.studio} · ${pick.year} · ${pick.episodes} сер. · ${pick.anilist_score}/10`;
    document.getElementById("r-desc").textContent = pick.description || `Жанры: ${(pick.genres || []).join(", ")}`;
    document.getElementById("random-modal").classList.remove("hidden");
  } catch (err) {
    showError(err.message);
  }
}

/* EVENT DELEGATION */
document.addEventListener("click", (e) => {
  const incBtn = e.target.closest("[data-inc-id]");
  if (incBtn) {
    e.stopPropagation();
    incProgress(incBtn.dataset.incId);
    return;
  }
  const addBtn = e.target.closest("[data-add-id]");
  if (addBtn) {
    e.stopPropagation();
    addFromCatalog(addBtn.dataset.addId);
    return;
  }
  const genreBtn = e.target.closest("[data-genre]");
  if (genreBtn) {
    const g = genreBtn.dataset.genre;
    state.genre = state.genre === g ? "" : g;
    refreshAll();
    return;
  }
  const openEl = e.target.closest("[data-open-id]");
  if (openEl) {
    openEditModal(openEl.dataset.openId);
    return;
  }
  const navBtn = e.target.closest("[data-tab]");
  if (navBtn) {
    switchTab(navBtn.dataset.tab);
    return;
  }
  const tabLink = e.target.closest("[data-tab-link]");
  if (tabLink) {
    e.preventDefault();
    switchTab(tabLink.dataset.tabLink);
  }
});

document.getElementById("btn-theme-toggle").addEventListener("click", toggleTheme);

document.querySelectorAll(".vt-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".vt-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.view = btn.dataset.view;
    refreshAll();
  });
});

document.querySelectorAll("#status-filters .filter-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("#status-filters .filter-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.status = btn.dataset.status;
    refreshAll();
  });
});

document.getElementById("btn-clear-genre").addEventListener("click", () => {
  state.genre = "";
  refreshAll();
});

document.getElementById("btn-go-catalog").addEventListener("click", () => switchTab("catalog"));

document.getElementById("btn-reset-search").addEventListener("click", () => {
  state.q = "";
  document.getElementById("search-input").value = "";
  loadCatalog("");
});

const searchInput = document.getElementById("search-input");
searchInput.addEventListener("input", (e) => {
  const value = e.target.value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.q = value;
    if (state.tab === "catalog") loadCatalog(state.q);
    else refreshAll();
  }, 250);
});
searchInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    clearTimeout(searchTimer);
    state.q = e.target.value.trim();
    if (state.tab === "catalog") loadCatalog(state.q);
    else refreshAll();
  }
});

/* MODALS */
document.getElementById("m-close").addEventListener("click", closeEditModal);
document.getElementById("m-cancel").addEventListener("click", closeEditModal);
document.getElementById("edit-modal").addEventListener("click", (e) => {
  if (e.target.id === "edit-modal") closeEditModal();
});
document.getElementById("m-save").addEventListener("click", async () => {
  if (!state.editingId) return;
  try {
    const rawScore = document.getElementById("m-score").value.trim();
    await apiFetch(`/api/v1/library/${encodeURIComponent(state.editingId)}`, {
      method: "PATCH",
      body: JSON.stringify({
        status: document.getElementById("m-status").value,
        progress: parseInt(document.getElementById("m-progress").value || "0", 10),
        user_score: rawScore === "" ? null : parseFloat(rawScore),
        note: document.getElementById("m-note").value.trim(),
      }),
    });
    closeEditModal();
    await refreshAll();
  } catch (err) {
    showError(err.message);
  }
});
document.getElementById("m-delete").addEventListener("click", async () => {
  if (!state.editingId) return;
  try {
    await apiFetch(`/api/v1/library/${encodeURIComponent(state.editingId)}`, { method: "DELETE" });
    closeEditModal();
    await refreshAll();
  } catch (err) {
    showError(err.message);
  }
});

document.getElementById("btn-random").addEventListener("click", openRandomAnime);
document.getElementById("r-reroll").addEventListener("click", openRandomAnime);
document.getElementById("r-close").addEventListener("click", () => {
  document.getElementById("random-modal").classList.add("hidden");
});
document.getElementById("random-modal").addEventListener("click", (e) => {
  if (e.target.id === "random-modal") document.getElementById("random-modal").classList.add("hidden");
});
document.getElementById("r-add").addEventListener("click", async () => {
  if (!state.randomPick) return;
  await addFromCatalog(state.randomPick.anilist_id);
  document.getElementById("random-modal").classList.add("hidden");
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeEditModal();
    document.getElementById("random-modal").classList.add("hidden");
  }
});

/* INIT */
const params = new URLSearchParams(window.location.search);
const urlTheme = params.get("theme");
if (urlTheme) {
  applyTheme(urlTheme);
} else {
  let savedPref = "paper";
  try {
    savedPref = localStorage.getItem("shiori_theme_pref") || "paper";
  } catch (_) {}
  applyTheme(savedPref);
}

const initialTab = params.get("tab");
refreshAll().then(() => {
  if (initialTab && VALID_TABS.includes(initialTab)) {
    switchTab(initialTab);
  }
});
