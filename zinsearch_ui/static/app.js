const state = {
  rows: [],
  indexesLoaded: false,
  page: 1,
  pageSize: 0,
  pageResultCount: 0,
  total: 0,
  totalPages: 0,
};

const elements = {};

document.addEventListener("DOMContentLoaded", () => {
  bindElements();
  restoreStateFromUrl();
  bindEvents();
  loadHistory();
  loadIndexes().then(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("index") && params.has("query")) {
      runSearch();
    }
  });
});

function bindElements() {
  elements.shell = document.querySelector(".app-shell");
  elements.form = document.querySelector("#search-form");
  elements.indexSelect = document.querySelector("#index-select");
  elements.pageSize = document.querySelector("#page-size");
  elements.queryInput = document.querySelector("#query-input");
  elements.statusLine = document.querySelector("#status-line");
  elements.paginationControls = document.querySelector("#pagination-controls");
  elements.resultsBody = document.querySelector("#results-body");
  elements.historyList = document.querySelector("#history-list");
  elements.refreshHistory = document.querySelector("#refresh-history");
  elements.sortButtons = Array.from(document.querySelectorAll(".sort-button"));
  elements.newSearchBtn = document.querySelector("#new-search-btn");
}

function bindEvents() {
  elements.form.addEventListener("submit", (event) => {
    event.preventDefault();
    updateUrlFromForm();
    runSearch();
  });

  // Enter to submit, Shift+Enter for newline
  elements.queryInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      elements.form.requestSubmit();
    }
  });

  elements.indexSelect.addEventListener("change", () => {
    updateUrlFromForm({ includeQuery: false });
  });

  elements.pageSize.addEventListener("change", () => {
    updateUrlFromForm({ preserveSort: true });
  });

  elements.sortButtons.forEach((button) => {
    button.addEventListener("click", () => {
      const column = button.dataset.sort;
      const params = new URLSearchParams(window.location.search);
      const currentColumn = params.get("sort");
      const currentDirection = params.get("dir") || "asc";
      params.set("sort", column);
      params.set("dir", currentColumn === column && currentDirection === "asc" ? "desc" : "asc");
      replaceUrl(params);
      renderRows();
      updateSortIndicators();
    });
  });

  elements.refreshHistory.addEventListener("click", loadHistory);

  // New Search button
  elements.newSearchBtn.addEventListener("click", () => {
    elements.queryInput.value = "";
    state.rows = [];
    state.page = 1;
    state.pageSize = getSelectedPageSize();
    state.pageResultCount = 0;
    state.total = 0;
    state.totalPages = 0;
    elements.resultsBody.innerHTML = "";
    renderPagination();
    setStatus("Gotowe.");
    updateUrlFromForm();
    elements.queryInput.focus();
  });
}

function restoreStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
  elements.queryInput.value = params.get("query") || "";
  const defaultPageSize = elements.shell.dataset.defaultPageSize || "50";
  elements.pageSize.value = params.get("size") || defaultPageSize;
  state.page = getCurrentPage(params);
  state.pageSize = getSelectedPageSize();
  renderPagination();
  updateSortIndicators();
}

// -- Data Loading --

async function loadIndexes() {
  setStatus("Ładowanie indeksów...");
  try {
    const response = await fetchJson("/api/indexes");
    elements.indexSelect.innerHTML = "";
    for (const indexName of response.indexes) {
      const option = document.createElement("option");
      option.value = indexName;
      option.textContent = indexName;
      elements.indexSelect.appendChild(option);
    }

    const params = new URLSearchParams(window.location.search);
    const selectedIndex = params.get("index");
    if (selectedIndex) {
      elements.indexSelect.value = selectedIndex;
      if (elements.indexSelect.value !== selectedIndex) {
        const option = document.createElement("option");
        option.value = selectedIndex;
        option.textContent = selectedIndex;
        elements.indexSelect.appendChild(option);
        elements.indexSelect.value = selectedIndex;
      }
    }

    state.indexesLoaded = true;
    setStatus(response.indexes.length ? "Gotowe." : "Nie znaleziono indeksów.");
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function loadHistory() {
  try {
    const response = await fetchJson("/api/history");
    renderHistory(response.history || []);
  } catch (error) {
    elements.historyList.innerHTML = `<div class="muted">${escapeHtml(error.message)}</div>`;
  }
}

function renderHistory(history) {
  elements.historyList.innerHTML = "";
  if (!history.length) {
    elements.historyList.innerHTML = '<div class="muted">Brak zapisanych wyszukiwań.</div>';
    return;
  }

  for (const item of history) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "history-item";
    button.innerHTML = `
      <span class="history-query"></span>
      <span class="history-meta"></span>
    `;
    button.querySelector(".history-query").textContent = item.query_text;
    button.querySelector(".history-meta").textContent = `${item.index_name} / ${item.usage_count}\u00d7`;
    button.addEventListener("click", () => {
      elements.indexSelect.value = item.index_name;
      if (elements.indexSelect.value !== item.index_name) {
        const option = document.createElement("option");
        option.value = item.index_name;
        option.textContent = item.index_name;
        elements.indexSelect.appendChild(option);
        elements.indexSelect.value = item.index_name;
      }
      elements.queryInput.value = item.query_text;
      updateUrlFromForm(true, true);
      runSearch();
    });
    elements.historyList.appendChild(button);
  }
}

// -- Search --

async function runSearch() {
  const requestBody = buildSearchRequest();
  if (!requestBody.index) {
    setStatus("Wybierz indeks.", true);
    return;
  }

  state.page = requestBody.page;
  state.pageSize = requestBody.size;
  state.pageResultCount = 0;
  state.total = 0;
  state.totalPages = 0;
  setStatus("Wyszukiwanie...");
  elements.resultsBody.innerHTML = "";
  renderPagination();

  try {
    const response = await fetchJson("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody),
    });
    const responseRows = Array.isArray(response.rows) ? response.rows : [];
    state.page = normalizePositiveInteger(response.page, requestBody.page);
    state.pageSize = normalizePositiveInteger(response.pageSize, requestBody.size);
    state.pageResultCount = responseRows.length;
    state.total = normalizeNonNegativeInteger(response.total, state.pageResultCount);
    state.totalPages = normalizeNonNegativeInteger(
      response.totalPages,
      state.total ? Math.ceil(state.total / state.pageSize) : 0,
    );

    if (state.totalPages > 0 && state.page > state.totalPages) {
      goToPage(state.totalPages);
      return;
    }

    state.rows = deduplicateRows(responseRows);
    renderRows();
    renderPagination();
    const took = response.took === null || response.took === undefined ? "" : ` w ${response.took} ms`;
    const sanitized = response.calendarIntervalRemoved ? " (usunięto parametr calendar_interval)" : "";
    setStatus(state.total ? `Znaleziono ${state.total} wyników${took}${sanitized}.` : `Nie znaleziono wyników${took}${sanitized}.`);
    loadHistory();
  } catch (error) {
    state.rows = [];
    state.pageResultCount = 0;
    state.total = 0;
    state.totalPages = 0;
    renderRows();
    renderPagination();
    setStatus(error.message, true);
  }
}

function buildSearchRequest() {
  return {
    index: elements.indexSelect.value,
    query: elements.queryInput.value,
    size: Number(elements.pageSize.value || elements.shell.dataset.defaultPageSize || 50),
    page: getCurrentPage(),
  };
}

async function openFile(documentPath) {
  await fetchJson("/api/open-file", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ documentPath }),
  });
}

function buildOpenFileUrl(documentPath) {
  return `/api/open-file?documentPath=${encodeURIComponent(documentPath)}`;
}

// -- Table Rendering --

function renderRows() {
  const rows = sortedRows();
  elements.resultsBody.innerHTML = "";

  if (!rows.length) {
    const row = document.createElement("tr");
    row.innerHTML = `<td colspan="3" class="empty-cell">${state.total > 0 ? "Brak wyników na tej stronie." : "Brak wyników."}</td>`;
    elements.resultsBody.appendChild(row);
    return;
  }

  for (const item of rows) {
    const row = document.createElement("tr");

    // Filename cell
    const filenameCell = document.createElement("td");
    filenameCell.className = "filename-cell";
    if (item.documentPath && item.filePath) {
      const link = document.createElement("a");
      link.href = buildOpenFileUrl(item.documentPath);
      link.textContent = item.filename || item.filePath || "Otwórz";
      link.title = item.filePath || item.fileUrl || "";
      link.addEventListener("click", async (event) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
          return;
        }

        event.preventDefault();
        try {
          await openFile(item.documentPath);
        } catch (error) {
          setStatus(error.message, true);
        }
      });
      filenameCell.appendChild(link);
    } else if (item.fileUrl) {
      const link = document.createElement("a");
      link.href = item.fileUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = item.filename || item.filePath || "Otwórz";
      link.title = item.filePath || item.fileUrl;
      filenameCell.appendChild(link);
    } else {
      const span = document.createElement("span");
      span.textContent = item.filename || item.filePath || "";
      span.title = item.filePath || "";
      filenameCell.appendChild(span);
    }

    // Score cell
    const scoreCell = document.createElement("td");
    scoreCell.className = "score-cell";
    scoreCell.textContent = typeof item.score === "number" ? item.score.toFixed(2) : "";

    // Content cell
    const contentCell = document.createElement("td");
    contentCell.className = "content-cell";
    contentCell.innerHTML = item.contentHtml || escapeHtml(item.content || "");

    row.appendChild(filenameCell);
    row.appendChild(scoreCell);
    row.appendChild(contentCell);
    elements.resultsBody.appendChild(row);
  }
}

function renderPagination() {
  const container = elements.paginationControls;
  container.innerHTML = "";

  if (state.totalPages <= 1) {
    container.hidden = true;
    return;
  }

  const previousButton = createPaginationButton("Poprzednia", state.page - 1, state.page <= 1);
  const nextButton = createPaginationButton("Następna", state.page + 1, state.page >= state.totalPages);
  const summary = document.createElement("span");
  summary.className = "pagination-summary";
  summary.textContent = `Strona ${state.page} z ${state.totalPages} · ${buildPaginationRangeLabel()}`;

  container.appendChild(previousButton);
  container.appendChild(summary);
  container.appendChild(nextButton);
  container.hidden = false;
}

function createPaginationButton(label, page, disabled) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost-button small pagination-button";
  button.textContent = label;
  button.disabled = disabled;
  button.addEventListener("click", () => {
    if (!disabled) {
      goToPage(page);
    }
  });
  return button;
}

function buildPaginationRangeLabel() {
  if (!state.total || !state.pageResultCount) {
    return `0 z ${state.total}`;
  }

  const start = (state.page - 1) * state.pageSize + 1;
  const end = Math.min(start + state.pageResultCount - 1, state.total);
  return `${start}-${end} z ${state.total}`;
}

function sortedRows() {
  const params = new URLSearchParams(window.location.search);
  const column = params.get("sort");
  const direction = params.get("dir") === "desc" ? -1 : 1;
  if (!column || !["filename", "score", "content"].includes(column)) {
    return [...state.rows];
  }

  return [...state.rows].sort((left, right) => {
    if (column === "score") {
      return ((Number(left.score) || 0) - (Number(right.score) || 0)) * direction;
    }
    const leftValue = String(left[column] || "").toLocaleLowerCase();
    const rightValue = String(right[column] || "").toLocaleLowerCase();
    return leftValue.localeCompare(rightValue) * direction;
  });
}

function deduplicateRows(rows) {
  const seen = new Map();
  for (const row of rows) {
    const key = row.filename || row.filePath || row.id;
    if (!key) continue;
    const existing = seen.get(key);
    if (!existing || (Number(row.score) || 0) > (Number(existing.score) || 0)) {
      seen.set(key, row);
    }
  }
  return [...seen.values()];
}

// -- URL / State --

function updateUrlFromForm({ includeQuery = true, preserveSort = false, resetPage = true } = {}) {
  const params = new URLSearchParams(window.location.search);
  const prevSort = params.get("sort");
  const prevDir = params.get("dir");
  if (elements.indexSelect.value) {
    params.set("index", elements.indexSelect.value);
  }
  params.delete("mode");
  params.set("size", elements.pageSize.value || elements.shell.dataset.defaultPageSize || "50");
  if (includeQuery) {
    params.set("query", elements.queryInput.value);
  }
  if (resetPage || !params.get("page")) {
    params.set("page", "1");
  }
  if (preserveSort) {
    if (prevSort) params.set("sort", prevSort); else params.delete("sort");
    if (prevDir) params.set("dir", prevDir); else params.delete("dir");
  }
  replaceUrl(params);
}

function goToPage(page) {
  const nextPage = Math.max(1, page);
  if (nextPage === getCurrentPage()) {
    return;
  }

  const params = new URLSearchParams(window.location.search);
  params.set("page", String(nextPage));
  replaceUrl(params);
  runSearch();
}

function updateSortIndicators() {
  const params = new URLSearchParams(window.location.search);
  const column = params.get("sort");
  const direction = params.get("dir") || "asc";
  elements.sortButtons.forEach((button) => {
    const indicator = button.querySelector(".sort-indicator");
    const isActive = button.dataset.sort === column;
    button.classList.toggle("active", isActive);
    indicator.textContent = isActive ? (direction === "asc" ? "\u25b2" : "\u25bc") : "";
  });
}

function getCurrentPage(params = new URLSearchParams(window.location.search)) {
  return normalizePositiveInteger(params.get("page"), 1);
}

function getSelectedPageSize() {
  return normalizePositiveInteger(elements.pageSize.value || elements.shell.dataset.defaultPageSize || 50, 50);
}

function normalizePositiveInteger(value, fallback) {
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function normalizeNonNegativeInteger(value, fallback) {
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback;
}

// -- Utilities --

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    window.location.href = "/login";
    throw new Error("Brak uwierzytelnienia.");
  }

  let body = {};
  try {
    body = await response.json();
  } catch (error) {
    body = {};
  }

  if (!response.ok) {
    throw new Error(body.error || `Żądanie nie powiodło się (status ${response.status}).`);
  }
  return body;
}

function replaceUrl(params) {
  const queryString = params.toString();
  const nextUrl = queryString ? `${window.location.pathname}?${queryString}` : window.location.pathname;
  window.history.replaceState({}, "", nextUrl);
  updateSortIndicators();
}

function setStatus(message, isError = false) {
  elements.statusLine.textContent = message;
  elements.statusLine.classList.toggle("error-text", isError);
}

function escapeHtml(value) {
  return String(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
