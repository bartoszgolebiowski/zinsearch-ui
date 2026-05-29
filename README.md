# ZincSearch UI

A small Python web app for searching ZincSearch indexes. It serves server-side HTML with vanilla JavaScript and CSS, stores search history in SQLite, and builds `file://` links from document paths.

## Features

- Browser login against ZincSearch using `POST /api/login`.
- Index selection from `GET /api/index_name`.
- Plain text search and advanced JSON search through `POST /es/{index}/_search`.
- Search history stored globally in SQLite.
- Selected index, query, mode, page size, sort column, and sort direction persisted in the URL.
- Results table with sortable `filename` and `content` columns.
- Highlighted content snippets using ZincSearch highlights when available, with a safe fallback highlighter.
- Filename links built from `FILE_ROOT_PATH` plus each result's `path` field.

## Expected Document Fields

Each search result is expected to store these fields in `_source`:

| Field | Used for |
| --- | --- |
| `filename` | Filename column and clickable label |
| `content` | Content column and highlighting |
| `path` | File path appended to `FILE_ROOT_PATH` |

## Setup

Clone the project, create `.env`, and start with one command:

```bash
cp .env.example .env
# edit .env with your values
docker compose up --build
```

Open `http://localhost:5000` in your browser.

Data is persisted in a named Docker volume (`app_data`) so the SQLite history survives container restarts. To stop the app, press `Ctrl+C` or run `docker compose down`.

## Environment

Set these values in `.env`:

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `ZINCSEARCH_URL` | yes | `http://localhost:4080` | ZincSearch base URL without trailing slash |
| `FILE_ROOT_PATH` | yes | empty | Network share or mounted directory used for file links |
| `SECRET_KEY` | recommended | generated per process | Set a long stable value for persistent browser sessions |
| `DATABASE_PATH` | no | `data/zinsearch_ui.sqlite3` | SQLite database path |
| `HOST` | no | `0.0.0.0` | Flask bind host |
| `PORT` | no | `5000` | Flask bind port |
| `ZINCSEARCH_VERIFY_TLS` | no | `true` | Set `false` for trusted self-signed internal TLS |
| `DEFAULT_PAGE_SIZE` | no | `50` | Result rows requested per search |
| `MAX_PAGE_SIZE` | no | `200` | Upper limit for requested rows |
| `HISTORY_LIMIT` | no | `50` | Maximum history rows returned to the UI |
| `REQUEST_TIMEOUT_SECONDS` | no | `20` | ZincSearch HTTP timeout |

Credentials are entered in the browser login form. The browser cookie stores only a random session token. The matching ZincSearch credentials are kept in SQLite so the server can use Basic Auth for index and search requests.

## Search Modes

Text mode builds an ES-compatible query over `filename` and `content`, requests highlights for `content`, and returns all-time results. It does not add any date filters.

JSON mode accepts a raw ZincSearch/Elasticsearch query object. Before sending it to ZincSearch, the server recursively removes every `calendar_interval` field so the app keeps the requested all-time behavior.

## File Links

The filename column uses this path composition:

```text
FILE_ROOT_PATH + result._source.path
```

If `path` is already absolute, the app uses it directly. Relative paths containing `..` are not linked. Some browsers block `file://` links from pages served over HTTP; when that happens, hover the filename to see the resolved path and open it through the OS file manager.

