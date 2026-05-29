from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote


MARKER_OPEN = "<mark>"
MARKER_CLOSE = "</mark>"


def build_plain_query(query_text: str, size: int) -> dict[str, Any]:
    query_text = query_text.strip()
    query: dict[str, Any]
    if query_text:
        query = {
            "query_string": {
                "query": query_text,
                "fields": ["filename^2", "content"],
                "default_operator": "and",
            }
        }
    else:
        query = {"match_all": {}}

    return {
        "from": 0,
        "size": size,
        "track_total_hits": True,
        "query": query,
        "highlight": {
            "pre_tags": [MARKER_OPEN],
            "post_tags": [MARKER_CLOSE],
            "fields": {
                "content": {"fragment_size": 260, "number_of_fragments": 4},
                "filename": {"fragment_size": 120, "number_of_fragments": 1},
            },
        },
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
        content = stringify(source.get("content") or "")
        document_path = stringify(source.get("path") or "")
        file_path, file_url = build_file_reference(file_root_path, document_path)

        rows.append(
            {
                "id": stringify(hit.get("_id") or ""),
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

    raw_content = highlight.get("content") or highlight.get("content.keyword")
    if isinstance(raw_content, list):
        return [stringify(item) for item in raw_content]
    if isinstance(raw_content, str):
        return [raw_content]
    return []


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


def build_file_reference(root: str, document_path: str) -> tuple[str, str | None]:
    root = root.strip()
    document_path = document_path.strip()
    if not document_path:
        return "", None
    if document_path.startswith("file://"):
        return document_path, document_path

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
    return root.rstrip("\\/") + separator + document_path.lstrip("\\/")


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


def stringify(value: Any) -> str:
    if value is None:
        return ""
    return str(value)
