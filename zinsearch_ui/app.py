from __future__ import annotations

import logging
import os
import subprocess
import sys
from functools import wraps
from typing import Any, Callable

from flask import Flask, Response, current_app, jsonify, redirect, render_template, request, send_file, session, url_for

logger = logging.getLogger(__name__)

from .config import Settings, load_settings
from .db import (
    create_auth_session,
    delete_auth_session,
    get_auth_session,
    get_history,
    init_app as init_db_app,
    init_db,
    record_search,
    touch_auth_session,
)
from .search import build_file_reference, build_plain_query, normalize_search_response
from .zinc import ZincSearchClient, ZincSearchError


def create_app() -> Flask:
    configure_logging()
    settings = load_settings()

    logger.info(f"ZincSearch URL: {settings.zincsearch_url}")
    logger.info(f"File Root Path: {settings.file_root_path}")

    app = Flask(__name__)
    app.config["SETTINGS"] = settings
    app.config["SECRET_KEY"] = settings.secret_key

    init_db_app(app)
    register_routes(app)
    register_cli(app)

    with app.app_context():
        init_db()

    return app


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        stream=sys.stdout,
        force=True,
    )


def register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command() -> None:
        init_db()
        print("Initialized SQLite database.")


def register_routes(app: Flask) -> None:
    @app.before_request
    def log_request() -> None:
        logger.info(f"HTTP request: {request.method} {request.path} from {request.remote_addr}")

    @app.get("/")
    def index() -> Response:
        if current_auth() is None:
            return redirect(url_for("login"))
        return redirect(url_for("search_page"))

    @app.get("/login")
    def login() -> str:
        if current_auth() is not None:
            return redirect(url_for("search_page"))
        return render_template("login.html", error=None)

    @app.post("/login")
    def login_submit() -> Response | str:
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        logger.info(f"Login submitted for username={username!r}")

        if not username or not password:
            return render_template("login.html", error="Nazwa użytkownika i hasło są wymagane."), 400

        try:
            zinc_client(username, password).login()
        except ZincSearchError as exc:
            logger.error(f"Login failed for username={username!r}: {exc}")
            return render_template("login.html", error=str(exc)), 401

        logger.info(f"Login succeeded for username={username!r}")
        token = create_auth_session(username, password)
        session.clear()
        session["auth_token"] = token
        session["username"] = username
        return redirect(url_for("search_page"))

    @app.post("/logout")
    def logout() -> Response:
        token = session.get("auth_token")
        if token:
            delete_auth_session(token)
        session.clear()
        return redirect(url_for("login"))

    @app.get("/search")
    @page_login_required
    def search_page() -> str:
        settings: Settings = current_app.config["SETTINGS"]
        return render_template(
            "search.html",
            username=session.get("username", ""),
            default_page_size=settings.default_page_size,
            max_page_size=settings.max_page_size,
        )

    @app.get("/api/indexes")
    @api_login_required
    def api_indexes() -> Response:
        username, password = require_auth_tuple()
        try:
            indexes = zinc_client(username, password).list_index_names()
        except ZincSearchError as exc:
            return api_error(str(exc), 502)
        return jsonify({"indexes": indexes})

    @app.get("/api/history")
    @api_login_required
    def api_history() -> Response:
        settings: Settings = current_app.config["SETTINGS"]
        requested_limit = request.args.get("limit", type=int) or settings.history_limit
        limit = max(1, min(requested_limit, settings.history_limit))
        return jsonify({"history": get_history(limit)})

    @app.post("/api/search")
    @api_login_required
    def api_search() -> Response:
        username, password = require_auth_tuple()
        settings: Settings = current_app.config["SETTINGS"]
        payload = request.get_json(silent=True) or {}

        index_name = str(payload.get("index") or "").strip()
        query_text = str(payload.get("query") or "").strip()
        size = normalize_size(payload.get("size"), settings)
        page = normalize_page(payload.get("page"))

        if not index_name:
            return api_error("Wybierz indeks przed wyszukiwaniem.", 400)

        try:
            search_payload = build_plain_query(query_text, size, page)
            calendar_interval_removed = False
            highlight_terms = [query_text]
            response_data = zinc_client(username, password).search(index_name, search_payload)
        except ValueError as exc:
            return api_error(str(exc), 400)
        except ZincSearchError as exc:
            return api_error(str(exc), 502)

        rows = normalize_search_response(response_data, settings.file_root_path, highlight_terms)
        if query_text:
            record_search("plain", index_name, query_text)

        hits = response_data.get("hits") or {}
        total = hits.get("total") or {}
        total_value = total.get("value", len(rows)) if isinstance(total, dict) else len(rows)
        total_pages = (total_value + size - 1) // size if total_value else 0

        return jsonify(
            {
                "rows": rows,
                "total": total_value,
                "page": page,
                "pageSize": size,
                "totalPages": total_pages,
                "took": response_data.get("took"),
                "calendarIntervalRemoved": calendar_interval_removed,
            }
        )

    @app.route("/api/open-file", methods=["GET", "POST"])
    def api_open_file() -> Response:
        if current_auth() is None:
            if request.method == "GET":
                return redirect(url_for("login"))
            return api_error("Brak uwierzytelnienia.", 401)

        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            payload = {}

        document_path = str(payload.get("documentPath") or request.args.get("documentPath") or "").strip()
        if not document_path:
            return api_error("Ścieżka dokumentu jest wymagana.", 400)

        settings: Settings = current_app.config["SETTINGS"]
        resolved_path, _ = build_file_reference(settings.file_root_path, document_path)
        # Preserve Windows UNC path format even on Linux
        if resolved_path.startswith("\\\\"):
            resolved_path = resolved_path.replace("/", "\\")
        else:
            resolved_path = os.path.normpath(resolved_path)
        if not resolved_path:
            return api_error("Nie można ustalić ścieżki pliku.", 400)
        if not os.path.exists(resolved_path):
            return api_error(f"Nie znaleziono pliku: {resolved_path}", 404)

        try:
            open_local_path(resolved_path)
        except OSError as exc:
            logger.error(f"Failed to open file {resolved_path!r}: {exc}")
            return api_error(f"Nie można otworzyć pliku: {exc}", 502)

        logger.info(f"Opened file path: {resolved_path}")
        if request.method == "GET":
            return redirect(request.referrer or url_for("search_page"))
        return jsonify({"path": resolved_path})

    @app.get("/api/download-file")
    def api_download_file() -> Response:
        if current_auth() is None:
            return redirect(url_for("login"))

        document_path = request.args.get("documentPath", "").strip()
        if not document_path:
            return api_error("Ścieżka dokumentu jest wymagana.", 400)

        settings: Settings = current_app.config["SETTINGS"]
        resolved_path, _ = build_file_reference(settings.file_root_path, document_path)
        if resolved_path.startswith("\\\\"):
            resolved_path = resolved_path.replace("/", "\\")
        else:
            resolved_path = os.path.normpath(resolved_path)
        if not resolved_path:
            return api_error("Nie można ustalić ścieżki pliku.", 400)

        # Security: verify the resolved path stays within FILE_ROOT_PATH
        root = settings.file_root_path.strip() if settings.file_root_path else ""
        if root:
            if root.startswith("\\\\"):
                root_norm = root.replace("/", "\\").rstrip("\\").lower()
                resolved_norm = resolved_path.lower()
            else:
                root_norm = os.path.normpath(root).lower()
                resolved_norm = os.path.normpath(resolved_path).lower()
            if resolved_norm != root_norm and not resolved_norm.startswith(root_norm + os.sep) and not resolved_norm.startswith(root_norm + "/") and not resolved_norm.startswith(root_norm + "\\\\"):
                return api_error("Dostęp do pliku jest zabroniony.", 403)

        if not os.path.isfile(resolved_path):
            return api_error(f"Nie znaleziono pliku: {resolved_path}", 404)

        logger.info(f"Serving file: {resolved_path}")
        return send_file(resolved_path, as_attachment=False)

    @app.get("/health")
    def health() -> Response:
        return jsonify({"status": "ok"})


def page_login_required(route: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(route)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if current_auth() is None:
            return redirect(url_for("login"))
        return route(*args, **kwargs)

    return wrapper


def api_login_required(route: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(route)
    def wrapper(*args: Any, **kwargs: Any) -> Response:
        if current_auth() is None:
            return api_error("Brak uwierzytelnienia.", 401)
        return route(*args, **kwargs)

    return wrapper


def current_auth() -> tuple[str, str] | None:
    token = session.get("auth_token")
    if not token:
        return None
    auth = get_auth_session(token)
    if auth is None:
        session.clear()
        return None
    touch_auth_session(token)
    return auth["username"], auth["password"]


def require_auth_tuple() -> tuple[str, str]:
    auth = current_auth()
    if auth is None:
        raise RuntimeError("Wymagane uwierzytelnienie")
    return auth


def open_local_path(path: str) -> None:
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]
        return
    command = ["open", path] if sys.platform == "darwin" else ["xdg-open", path]
    subprocess.Popen(command)


def zinc_client(username: str, password: str) -> ZincSearchClient:
    settings: Settings = current_app.config["SETTINGS"]
    logger.info(
        f"Creating ZincSearch client: base_url={settings.zincsearch_url}, "
        f"verify_tls={settings.zincsearch_verify_tls}, timeout={settings.request_timeout_seconds}, "
        f"username={username!r}"
    )
    return ZincSearchClient(
        base_url=settings.zincsearch_url,
        username=username,
        password=password,
        verify_tls=settings.zincsearch_verify_tls,
        timeout_seconds=settings.request_timeout_seconds,
    )


def normalize_size(value: Any, settings: Settings) -> int:
    try:
        requested = int(value)
    except (TypeError, ValueError):
        requested = settings.default_page_size
    return max(1, min(requested, settings.max_page_size))


def normalize_page(value: Any) -> int:
    try:
        requested = int(value)
    except (TypeError, ValueError):
        requested = 1
    return max(1, requested)


def api_error(message: str, status_code: int) -> Response:
    response = jsonify({"error": message})
    response.status_code = status_code
    return response
