from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote, unquote, urlsplit


MARKER_OPEN = "<mark>"
MARKER_CLOSE = "</mark>"
CONTENT_FIELD_NAMES = ("content", "tresc")


def build_highlight_config() -> dict[str, Any]:
    return {
        "pre_tags": [MARKER_OPEN],
        "post_tags": [MARKER_CLOSE],
        "fields": {
            "content": {"fragment_size": 260, "number_of_fragments": 4},
            "tresc": {"fragment_size": 260, "number_of_fragments": 4},
        },
    }


def build_plain_query(query_text: str, size: int, page: int = 1) -> dict[str, Any]:
    query_text = query_text.strip()
    page = max(1, page)
    query: dict[str, Any]
    if query_text:
        query = {
            "multi_match": {
                "query": query_text,
                "fields": list(CONTENT_FIELD_NAMES),
                "operator": "and",
            }
        }
    else:
        query = {"match_all": {}}

    return {
        "from": (page - 1) * size,
        "size": size,
        "track_total_hits": True,
        "query": query,
        "highlight": build_highlight_config(),
    }


def remove_calendar_interval(value: Any) -> tuple[Any, bool]:
    if isinstance(value, dict):
        removed_any = False
        cleaned: dict[str, Any] = {}
        for key, child_value in value.items():
            if str(key).lower() == "calendar_interval":
                removed_any = True
                continue
            cleaned_value, child_removed = remove_calendar_interval(child_value)
            cleaned[key] = cleaned_value
            removed_any = removed_any or child_removed
        return cleaned, removed_any

    if isinstance(value, list):
        cleaned_items = []
        removed_any = False
        for item in value:
            cleaned_item, child_removed = remove_calendar_interval(item)
            cleaned_items.append(cleaned_item)
            removed_any = removed_any or child_removed
        return cleaned_items, removed_any

    return value, False


def normalize_search_response(
    response_data: dict[str, Any], file_root_path: str, highlight_terms: list[str]
) -> list[dict[str, Any]]:
    hits = response_data.get("hits") or {}
    raw_rows = hits.get("hits") or []
    if not isinstance(raw_rows, list):
        return []

    rows: list[dict[str, Any]] = []
    for hit in raw_rows:
        if not isinstance(hit, dict):
            continue

        source = hit.get("_source") or {}
        if not isinstance(source, dict):
            source = {}

        filename = stringify(source.get("filename") or hit.get("_id") or "")
        content = stringify(first_present_value(source, CONTENT_FIELD_NAMES) or "")
        document_path = stringify(source.get("path") or source.get("filename") or "")
        file_path, file_url = build_file_reference(file_root_path, document_path)

        rows.append(
            {
                "id": stringify(hit.get("_id") or ""),
                "documentPath": document_path,
                "filename": filename,
                "content": content,
                "contentHtml": highlighted_content(hit, content, highlight_terms),
                "filePath": file_path,
                "fileUrl": file_url,
                "score": hit.get("_score"),
            }
        )

    return rows


def highlighted_content(hit: dict[str, Any], content: str, highlight_terms: list[str]) -> str:
    snippets = extract_highlight_snippets(hit)
    if snippets:
        return " <span class=\"snippet-gap\">...</span> ".join(sanitize_highlight_snippet(item) for item in snippets)
    return highlight_plain_text(content, highlight_terms)


def extract_highlight_snippets(hit: dict[str, Any]) -> list[str]:
    highlight = hit.get("highlight") or {}
    if not isinstance(highlight, dict):
        return []

    for field_name in CONTENT_FIELD_NAMES:
        raw_content = highlight.get(field_name) or highlight.get(f"{field_name}.keyword")
        if isinstance(raw_content, list):
            return [stringify(item) for item in raw_content]
        if isinstance(raw_content, str):
            return [raw_content]
    return []


def first_present_value(source: dict[str, Any], field_names: tuple[str, ...]) -> Any:
    for field_name in field_names:
        value = source.get(field_name)
        if value is not None and value != "":
            return value
    return None


def sanitize_highlight_snippet(snippet: str) -> str:
    escaped = html.escape(snippet)
    return (
        escaped.replace("&lt;mark&gt;", MARKER_OPEN)
        .replace("&lt;/mark&gt;", MARKER_CLOSE)
        .replace("&lt;em&gt;", MARKER_OPEN)
        .replace("&lt;/em&gt;", MARKER_CLOSE)
    )


def highlight_plain_text(content: str, highlight_terms: list[str]) -> str:
    escaped = html.escape(content)
    terms = extract_plain_terms(highlight_terms)
    if not terms:
        return escaped

    pattern = re.compile("(" + "|".join(re.escape(html.escape(term)) for term in terms) + ")", re.IGNORECASE)
    return pattern.sub(lambda match: f"{MARKER_OPEN}{match.group(0)}{MARKER_CLOSE}", escaped)


def extract_plain_terms(values: list[str]) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for value in values:
        for term in re.findall(r"[\w.-]+", value):
            normalized = term.lower()
            if len(normalized) < 2 or normalized in seen:
                continue
            seen.add(normalized)
            terms.append(term)
    return sorted(terms, key=len, reverse=True)


def extract_highlight_terms(payload: dict[str, Any]) -> list[str]:
    collected: list[str] = []
    collect_highlight_terms(payload, collected)
    return extract_plain_terms(collected)


def collect_highlight_terms(value: Any, collected: list[str]) -> None:
    if isinstance(value, dict):
        for key, child_value in value.items():
            normalized_key = str(key).lower()
            if normalized_key in {"query_string", "simple_query_string", "multi_match", "combined_fields"}:
                collect_query_clause_terms(child_value, collected)
                continue
            if normalized_key in {"match", "match_phrase", "match_phrase_prefix", "term", "prefix", "wildcard", "regexp", "fuzzy"}:
                collect_field_clause_terms(child_value, collected)
                continue
            if normalized_key == "terms":
                collect_terms_clause_terms(child_value, collected)
                continue
            collect_highlight_terms(child_value, collected)
        return

    if isinstance(value, list):
        for item in value:
            collect_highlight_terms(item, collected)


def collect_query_clause_terms(value: Any, collected: list[str]) -> None:
    if not isinstance(value, dict):
        return
    query_value = value.get("query")
    if is_term_value(query_value):
        collected.append(stringify(query_value))


def collect_field_clause_terms(value: Any, collected: list[str]) -> None:
    if not isinstance(value, dict):
        return

    for clause_value in value.values():
        if is_term_value(clause_value):
            collected.append(stringify(clause_value))
            continue
        if not isinstance(clause_value, dict):
            continue

        query_value = clause_value.get("query")
        if is_term_value(query_value):
            collected.append(stringify(query_value))

        value_value = clause_value.get("value")
        if is_term_value(value_value):
            collected.append(stringify(value_value))


def collect_terms_clause_terms(value: Any, collected: list[str]) -> None:
    if not isinstance(value, dict):
        return

    for clause_value in value.values():
        if not isinstance(clause_value, list):
            continue
        for item in clause_value:
            if is_term_value(item):
                collected.append(stringify(item))


def is_term_value(value: Any) -> bool:
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def build_file_reference(root: str, document_path: str) -> tuple[str, str | None]:
    root = root.strip()
    document_path = document_path.strip()
    if not document_path:
        return "", None
    if document_path.startswith("file://"):
        return file_url_to_path(document_path), document_path

    if is_relative_path(document_path):
        if has_path_traversal(document_path):
            return document_path, None
        full_path = join_paths(root, document_path) if root else document_path
    else:
        full_path = document_path

    return full_path, path_to_file_url(full_path)


def is_relative_path(path: str) -> bool:
    if path.startswith("/") or path.startswith("\\\\"):
        return False
    return re.match(r"^[A-Za-z]:[\\/]", path) is None


def has_path_traversal(path: str) -> bool:
    return any(part == ".." for part in re.split(r"[\\/]+", path))


def join_paths(root: str, document_path: str) -> str:
    separator = "\\" if "\\" in root and "/" not in root else "/"
    result = root.rstrip("\\/") + separator + document_path.lstrip("\\/")
    # Normalize internal separators to match the separator style
    if separator == "\\":
        result = result.replace("/", "\\")
    else:
        result = result.replace("\\", "/")
    return result


def path_to_file_url(path: str) -> str:
    normalized = path.replace("\\", "/")
    if path.startswith("\\\\"):
        unc_path = path.lstrip("\\").replace("\\", "/")
        return "file://" + quote(unc_path, safe="/:")
    if re.match(r"^[A-Za-z]:/", normalized):
        return "file:///" + quote(normalized, safe="/:")
    if normalized.startswith("/"):
        return "file://" + quote(normalized, safe="/:")
    return "file://" + quote(normalized, safe="/:")


def file_url_to_path(file_url: str) -> str:
    parsed = urlsplit(file_url)
    if parsed.scheme != "file":
        return file_url

    decoded_path = unquote(parsed.path or "")
    if parsed.netloc:
        return "\\\\" + parsed.netloc + decoded_path.replace("/", "\\")
    if re.match(r"^/[A-Za-z]:", decoded_path):
        return decoded_path.lstrip("/").replace("/", "\\")
    return decoded_path or file_url


def stringify(value: Any) -> str:
    if value is None:
        return ""
    return str(value)
