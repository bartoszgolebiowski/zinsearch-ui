const state = {
  rows: [],
  indexesLoaded: false,
};

const elements = {};

document.addEventListener("DOMContentLoaded", () => {
  bindElements();
  restoreStateFromUrl();
  bindEvents();
  loadIndexes().then(() => {
    loadHistory();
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
  elements.resultsBody = document.querySelector("#results-body");
  elements.historyList = document.querySelector("#history-list");
  elements.refreshHistory = document.querySelector("#refresh-history");
  elements.sortButtons = Array.from(document.querySelectorAll(".sort-button"));
}

function bindEvents() {
  elements.form.addEventListener("submit", (event) => {
    event.preventDefault();
    updateUrlFromForm();
    runSearch();
  });

  elements.indexSelect.addEventListener("change", () => {
    updateUrlFromForm(false);
  });

  document.querySelectorAll("input[name='mode']").forEach((input) => {
    input.addEventListener("change", () => updateUrlFromForm(false));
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
}

function restoreStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const mode = params.get("mode") || "plain";
  const modeInput = document.querySelector(`input[name='mode'][value='${cssEscape(mode)}']`);
  if (modeInput) {
    modeInput.checked = true;
  }

  elements.queryInput.value = params.get("query") || "";
  const defaultPageSize = elements.shell.dataset.defaultPageSize || "50";
  elements.pageSize.value = params.get("size") || defaultPageSize;
  updateSortIndicators();
}

async function loadIndexes() {
  setStatus("Loading indexes...");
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
    setStatus(response.indexes.length ? "Ready." : "No indexes found.");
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
    elements.historyList.innerHTML = '<div class="muted">No searches yet.</div>';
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
    button.querySelector(".history-meta").textContent = `${item.index_name} / ${item.mode} / ${item.usage_count}`;
    button.addEventListener("click", () => {
      elements.indexSelect.value = item.index_name;
      if (elements.indexSelect.value !== item.index_name) {
        const option = document.createElement("option");
        option.value = item.index_name;
        option.textContent = item.index_name;
        elements.indexSelect.appendChild(option);
        elements.indexSelect.value = item.index_name;
      }
      const modeInput = document.querySelector(`input[name='mode'][value='${cssEscape(item.mode)}']`);
      if (modeInput) {
        modeInput.checked = true;
      }
      elements.queryInput.value = item.query_text;
      updateUrlFromForm();
      runSearch();
    });
    elements.historyList.appendChild(button);
  }
}

async function runSearch() {
  const requestBody = buildSearchRequest();
  if (!requestBody.index) {
    setStatus("Select an index.", true);
    return;
  }

  setStatus("Searching...");
  elements.resultsBody.innerHTML = "";

  try {
    const response = await fetchJson("/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody),
    });
    state.rows = response.rows || [];
    renderRows();
    const total = Number.isFinite(response.total) ? response.total : state.rows.length;
    const took = response.took === null || response.took === undefined ? "" : ` in ${response.took} ms`;
    const sanitized = response.calendarIntervalRemoved ? " calendar_interval removed." : "";
    setStatus(`${state.rows.length} shown / ${total} total${took}.${sanitized}`);
    loadHistory();
  } catch (error) {
    setStatus(error.message, true);
  }
}

function buildSearchRequest() {
  return {
    index: elements.indexSelect.value,
    mode: currentMode(),
    query: elements.queryInput.value,
    size: Number(elements.pageSize.value || elements.shell.dataset.defaultPageSize || 50),
  };
}

function renderRows() {
  const rows = sortedRows();
  elements.resultsBody.innerHTML = "";

  if (!rows.length) {
    const row = document.createElement("tr");
    row.innerHTML = '<td colspan="2" class="empty-cell">No results.</td>';
    elements.resultsBody.appendChild(row);
    return;
  }

  for (const item of rows) {
    const row = document.createElement("tr");

    const filenameCell = document.createElement("td");
    filenameCell.className = "filename-cell";
    if (item.fileUrl) {
      const link = document.createElement("a");
      link.href = item.fileUrl;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = item.filename || item.filePath || "Open";
      link.title = item.filePath || item.fileUrl;
      filenameCell.appendChild(link);
    } else {
      const span = document.createElement("span");
      span.textContent = item.filename || item.filePath || "";
      span.title = item.filePath || "";
      filenameCell.appendChild(span);
    }

    const contentCell = document.createElement("td");
    contentCell.className = "content-cell";
    contentCell.innerHTML = item.contentHtml || escapeHtml(item.content || "");

    row.appendChild(filenameCell);
    row.appendChild(contentCell);
    elements.resultsBody.appendChild(row);
  }
}

function sortedRows() {
  const params = new URLSearchParams(window.location.search);
  const column = params.get("sort");
  const direction = params.get("dir") === "desc" ? -1 : 1;
  if (!column || !["filename", "content"].includes(column)) {
    return [...state.rows];
  }

  return [...state.rows].sort((left, right) => {
    const leftValue = String(left[column] || "").toLocaleLowerCase();
    const rightValue = String(right[column] || "").toLocaleLowerCase();
    return leftValue.localeCompare(rightValue) * direction;
  });
}

function updateUrlFromForm(includeQuery = true) {
  const params = new URLSearchParams(window.location.search);
  if (elements.indexSelect.value) {
    params.set("index", elements.indexSelect.value);
  }
  params.set("mode", currentMode());
  params.set("size", elements.pageSize.value || elements.shell.dataset.defaultPageSize || "50");
  if (includeQuery) {
    params.set("query", elements.queryInput.value);
  }
  replaceUrl(params);
}

function updateSortIndicators() {
  const params = new URLSearchParams(window.location.search);
  const column = params.get("sort");
  const direction = params.get("dir") || "asc";
  elements.sortButtons.forEach((button) => {
    const indicator = button.querySelector(".sort-indicator");
    const isActive = button.dataset.sort === column;
    button.classList.toggle("active", isActive);
    indicator.textContent = isActive ? direction : "";
  });
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    window.location.href = "/login";
    throw new Error("Not authenticated.");
  }

  let body = {};
  try {
    body = await response.json();
  } catch (error) {
    body = {};
  }

  if (!response.ok) {
    throw new Error(body.error || `Request failed with status ${response.status}.`);
  }
  return body;
}

function currentMode() {
  const selected = document.querySelector("input[name='mode']:checked");
  return selected ? selected.value : "plain";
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

function cssEscape(value) {
  if (window.CSS && typeof window.CSS.escape === "function") {
    return window.CSS.escape(value);
  }
  return String(value).replace(/'/g, "\\'");
}
