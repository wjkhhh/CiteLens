# 功能：提供项目内真实服务 provider 共用的 JSON HTTP 客户端。
from __future__ import annotations

import json
from http.client import IncompleteRead, InvalidURL
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class JsonHttpError(RuntimeError):
    """Raised with a safe, standardized summary of a JSON HTTP request failure."""

    def __init__(
        self,
        *,
        reason: str,
        host: str,
        status_code: int | None = None,
    ) -> None:
        self.reason = reason
        self.host = host
        self.status_code = status_code
        status = f"HTTP {status_code} " if status_code is not None else ""
        super().__init__(f"{status}{host}: {reason}")


class JsonHttpClient:
    """Small standard-library JSON HTTP client used by optional real providers."""

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        timeout: int = 30,
    ) -> dict[str, Any]:
        host = _safe_host(url)
        body = None
        request_headers = {"Accept": "application/json", **(headers or {})}
        try:
            if payload is not None:
                body = json.dumps(payload).encode("utf-8")
                request_headers["Content-Type"] = "application/json"
        except (TypeError, ValueError, OverflowError):
            raise JsonHttpError(reason="invalid_json", host=host) from None

        try:
            request = Request(url, data=body, headers=request_headers, method=method.upper())
            with urlopen(request, timeout=timeout) as response:  # noqa: S310 - configured URLs only
                response_bytes = response.read()
        except HTTPError as exc:
            raise JsonHttpError(reason="http_error", host=host, status_code=exc.code) from None
        except TimeoutError:
            raise JsonHttpError(reason="timeout", host=host) from None
        except URLError as exc:
            reason = "timeout" if isinstance(exc.reason, TimeoutError) else "url_error"
            raise JsonHttpError(reason=reason, host=host) from None
        except IncompleteRead:
            raise JsonHttpError(reason="url_error", host=host) from None
        except (InvalidURL, ValueError, OSError):
            raise JsonHttpError(reason="url_error", host=host) from None

        try:
            response_body = response_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raise JsonHttpError(reason="invalid_json", host=host) from None
        if not response_body:
            raise JsonHttpError(reason="empty_response", host=host)
        try:
            data = json.loads(response_body)
        except json.JSONDecodeError:
            raise JsonHttpError(reason="invalid_json", host=host) from None
        if not isinstance(data, dict):
            raise JsonHttpError(reason="non_object_response", host=host)
        return data


def _safe_host(url: str) -> str:
    try:
        return urlsplit(url).hostname or "unknown"
    except ValueError:
        return "unknown"
