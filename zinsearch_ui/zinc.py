from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import requests
from requests import Response

logger = logging.getLogger(__name__)


class ZincSearchError(RuntimeError):
    pass


class ZincSearchClient:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        verify_tls: bool,
        timeout_seconds: float,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.verify_tls = verify_tls
        self.timeout_seconds = timeout_seconds
        self.session = requests.Session()
        self.session.auth = (username, password)

    def login(self) -> None:
        response = self._request(
            "POST",
            "/api/login",
            json={"_id": self.username, "password": self.password},
            use_basic_auth=False,
        )
        body = parse_json(response)
        if isinstance(body, dict) and body.get("validated") is False:
            raise ZincSearchError("ZincSearch odrzucił te dane logowania.")

    def list_index_names(self) -> list[str]:
        response = self._request("GET", "/api/index_name")
        body = parse_json(response)
        if isinstance(body, list):
            return sorted(str(item) for item in body)

        fallback_response = self._request("GET", "/api/index", params={"page_num": 1, "page_size": 1000})
        fallback_body = parse_json(fallback_response)
        indexes = fallback_body.get("list", []) if isinstance(fallback_body, dict) else []
        names: list[str] = []
        for item in indexes:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("index") or item.get("_id")
            if name:
                names.append(str(name))
        return sorted(names)

    def search(self, index_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        quoted_index = quote(index_name, safe="")
        response = self._request("POST", f"/es/{quoted_index}/_search", json=payload)
        body = parse_json(response)
        if not isinstance(body, dict):
            raise ZincSearchError("ZincSearch zwrócił nieoczekiwaną odpowiedź wyszukiwania.")
        return body

    def _request(self, method: str, path: str, use_basic_auth: bool = True, **kwargs: Any) -> Response:
        url = f"{self.base_url}{path}"
        auth = self.session.auth if use_basic_auth else None
        logger.info(f">>> REQUEST: {method} {url}")
        logger.info(f"    use_basic_auth={use_basic_auth}, auth={'set' if auth else 'none'}")
        if "json" in kwargs:
            safe_body = {k: ("***" if k == "password" else v) for k, v in kwargs["json"].items()}
            logger.info(f"    body: {safe_body}")
        try:
            response = self.session.request(
                method,
                url,
                auth=auth,
                timeout=self.timeout_seconds,
                verify=self.verify_tls,
                **kwargs,
            )
        except requests.RequestException as exc:
            logger.error(f"    EXCEPTION: {type(exc).__name__}: {exc}")
            raise ZincSearchError(f"Nie można połączyć się z ZincSearch: {exc}") from exc

        logger.info(f"<<< RESPONSE: {response.status_code} {response.reason}")
        logger.info(f"    body: {response.text[:500]}")

        if response.status_code == 401:
            raise ZincSearchError("Uwierzytelnienie w ZincSearch nie powiodło się.")
        if response.status_code >= 400:
            message = extract_error_message(response)
            raise ZincSearchError(f"Żądanie do ZincSearch nie powiodło się ({response.status_code}): {message}")
        return response


def parse_json(response: Response) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise ZincSearchError("ZincSearch zwrócił nieprawidłowy JSON.") from exc


def extract_error_message(response: Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or response.reason

    if isinstance(body, dict):
        return str(body.get("error") or body.get("message") or body)
    return str(body)
