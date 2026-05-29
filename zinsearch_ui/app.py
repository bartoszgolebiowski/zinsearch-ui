from __future__ import annotations

import json
from functools import wraps
from typing import Any, Callable

from flask import Flask, Response, current_app, jsonify, redirect, render_template, request, session, url_for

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
from .search import build_plain_query, normalize_search_response, remove_calendar_interval
from .zinc import ZincSearchClient, ZincSearchError


def create_app() -> Flask:
    settings = load_settings()

    app = Flask(__name__)
    app.config["SETTINGS"] = settings
    app.config["SECRET_KEY"] = settings.secret_key

    init_db_app(app)
    register_routes(app)
    register_cli(app)

    with app.app_context():
        init_db()

    return app


def register_cli(app: Flask) -> None:
    @app.cli.command("init-db")
    def init_db_command() -> None:
        init_db()
        print("Initialized SQLite database.")


def register_routes(app: Flask) -> None:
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

        if not username or not password:
            return render_template("login.html", error="Username and password are required."), 400

        try:
            zinc_client(username, password).login()
        except ZincSearchError as exc:
            return render_template("login.html", error=str(exc)), 401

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
        mode = str(payload.get("mode") or "plain").strip().lower()
        query_text = str(payload.get("query") or "").strip()
        size = normalize_size(payload.get("size"), settings)

        if not index_name:
            return api_error("Select an index before searching.", 400)
        if mode not in {"plain", "advanced"}:
            return api_error("Unsupported search mode.", 400)

        try:
            if mode == "advanced":
                search_payload, calendar_interval_removed = build_advanced_payload(query_text, size)
                highlight_terms: list[str] = []
            else:
                search_payload = build_plain_query(query_text, size)
                calendar_interval_removed = False
                highlight_terms = [query_text]

            response_data = zinc_client(username, password).search(index_name, search_payload)
        except ValueError as exc:
            return api_error(str(exc), 400)
        except ZincSearchError as exc:
            return api_error(str(exc), 502)

        rows = normalize_search_response(response_data, settings.file_root_path, highlight_terms)
        if query_text:
            record_search(mode, index_name, query_text)

        hits = response_data.get("hits") or {}
        total = hits.get("total") or {}
        total_value = total.get("value", len(rows)) if isinstance(total, dict) else len(rows)

        return jsonify(
            {
                "rows": rows,
                "total": total_value,
                "took": response_data.get("took"),
                "calendarIntervalRemoved": calendar_interval_removed,
            }
        )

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
            return api_error("Not authenticated.", 401)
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
        raise RuntimeError("Authentication required")
    return auth


def zinc_client(username: str, password: str) -> ZincSearchClient:
    settings: Settings = current_app.config["SETTINGS"]
    return ZincSearchClient(
        base_url=settings.zincsearch_url,
        username=username,
        password=password,
        verify_tls=settings.zincsearch_verify_tls,
        timeout_seconds=settings.request_timeout_seconds,
    )


def build_advanced_payload(query_text: str, size: int) -> tuple[dict[str, Any], bool]:
    if not query_text:
        raise ValueError("Advanced search requires a JSON query.")
    try:
        raw_payload = json.loads(query_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON query: {exc.msg}.") from exc
    if not isinstance(raw_payload, dict):
        raise ValueError("Advanced search query must be a JSON object.")

    sanitized_payload, removed = remove_calendar_interval(raw_payload)
    sanitized_payload.setdefault("size", size)
    sanitized_payload.setdefault("track_total_hits", True)
    return sanitized_payload, removed


def normalize_size(value: Any, settings: Settings) -> int:
    try:
        requested = int(value)
    except (TypeError, ValueError):
        requested = settings.default_page_size
    return max(1, min(requested, settings.max_page_size))


def api_error(message: str, status_code: int) -> Response:
    response = jsonify({"error": message})
    response.status_code = status_code
    return response
