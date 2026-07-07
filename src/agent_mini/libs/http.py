# 功能：提供项目内真实服务 provider 共用的 JSON HTTP 客户端。
from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class JsonHttpError(RuntimeError):
    """Raised when a JSON HTTP request fails."""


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
        body = None
        request_headers = {"Accept": "application/json", **(headers or {})}
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            request_headers["Content-Type"] = "application/json"

        request = Request(url, data=body, headers=request_headers, method=method.upper())
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310 - configured URLs only
                response_body = response.read().decode("utf-8")
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise JsonHttpError(f"HTTP {exc.code} from {url}: {detail}") from exc
        except URLError as exc:
            raise JsonHttpError(f"Failed to reach {url}: {exc.reason}") from exc

        if not response_body:
            return {}
        data = json.loads(response_body)
        if not isinstance(data, dict):
            raise JsonHttpError(f"Expected JSON object from {url}.")
        return data
