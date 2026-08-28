# 功能：实现阶段 E/G 最小 MCP JSON-RPC/Stdio Server 和 query_knowledge_hub 工具。
"""Minimal dependency-free MCP JSON-RPC server for stdio transport."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable
from typing import Any, TextIO

from agent_mini.retrieval.pipeline import RetrievalPipeline, RetrievalResponse

JSONRPC_VERSION = "2.0"
PROTOCOL_VERSION = "2025-06-18"
TOOL_NAME = "query_knowledge_hub"


class McpServer:
    """Handles the MVP MCP methods required by Stage E."""

    def __init__(
        self,
        pipeline_factory: Callable[[], RetrievalPipeline],
        *,
        default_top_k: int = 5,
        default_collection: str = "default",
    ) -> None:
        self._pipeline_factory = pipeline_factory
        self._pipeline: RetrievalPipeline | None = None
        self.default_top_k = default_top_k
        self.default_collection = default_collection

    def handle_message(
        self,
        message: dict[str, Any],
        *,
        error_reporter: Callable[[str], None] | None = None,
    ) -> dict[str, Any] | None:
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params", {})

        if request_id is None:
            return None
        if message.get("jsonrpc") != JSONRPC_VERSION:
            return _error(request_id, -32600, "Invalid JSON-RPC version.")
        if not isinstance(method, str):
            return _error(request_id, -32600, "JSON-RPC method must be a string.")
        if not isinstance(params, dict):
            return _error(request_id, -32602, "JSON-RPC params must be an object.")

        try:
            if method == "initialize":
                return _result(request_id, self._initialize(params))
            if method == "tools/list":
                return _result(request_id, {"tools": [_query_tool_schema()]})
            if method == "tools/call":
                return _result(request_id, self._call_tool(params))
            return _error(request_id, -32601, f"Method not found: {method}")
        except ValueError as exc:
            return _error(request_id, -32602, str(exc))
        except Exception as exc:
            if error_reporter is not None:
                detail = str(exc).replace("\r", "\\r").replace("\n", "\\n")
                error_reporter(f"{type(exc).__name__}: {detail}")
            return _error(request_id, -32603, "Internal error.")

    def _initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        requested_version = params.get("protocolVersion")
        protocol_version = (
            requested_version if isinstance(requested_version, str) else PROTOCOL_VERSION
        )
        return {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "agent-mini", "version": "0.1.0"},
        }

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments", {})
        if name != TOOL_NAME:
            raise ValueError(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object.")

        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string.")

        top_k = _coerce_top_k(arguments.get("top_k"), self.default_top_k)
        collection = arguments.get("collection", self.default_collection)
        if collection is not None and not isinstance(collection, str):
            raise ValueError("collection must be a string when provided.")

        response = self._pipeline_instance.query(
            query.strip(),
            top_k=top_k,
            collection=collection or None,
        )
        return _tool_result(response)

    @property
    def _pipeline_instance(self) -> RetrievalPipeline:
        if self._pipeline is None:
            self._pipeline = self._pipeline_factory()
        return self._pipeline


def run_stdio_server(
    server: McpServer,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    input_stream = stdin or sys.stdin
    output_stream = stdout or sys.stdout
    error_stream = stderr or sys.stderr

    def report_error(message: str) -> None:
        error_stream.write(message + "\n")
        error_stream.flush()

    for line in input_stream:
        if not line.strip():
            continue
        response = _handle_line(server, line, error_reporter=report_error)
        if response is None:
            continue
        output_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
        output_stream.flush()
    return 0


def _handle_line(
    server: McpServer,
    line: str,
    *,
    error_reporter: Callable[[str], None] | None = None,
) -> dict[str, Any] | None:
    try:
        message = json.loads(line)
    except json.JSONDecodeError as exc:
        return _error(None, -32700, f"Parse error: {exc.msg}")
    if not isinstance(message, dict):
        return _error(None, -32600, "JSON-RPC message must be an object.")
    return server.handle_message(message, error_reporter=error_reporter)


def _query_tool_schema() -> dict[str, Any]:
    return {
        "name": TOOL_NAME,
        "title": "Query Knowledge Hub",
        "description": "Query the local agent-mini knowledge hub and return citations.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Question or search query.",
                },
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Maximum number of chunks to return.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection filter.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    }


def _tool_result(response: RetrievalResponse) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": _format_markdown(response)}],
        "structuredContent": response.to_dict(),
        "isError": False,
    }


def _format_markdown(response: RetrievalResponse) -> str:
    if not response.answerable:
        reason = response.no_answer_reason or "unknown"
        return f"## Knowledge Hub\n\nNo answer: {reason}."

    if response.answer:
        lines = ["## Knowledge Hub Answer", "", response.answer.strip()]
        if response.citations:
            lines.extend(["", "## Citations", ""])
            for index, citation in enumerate(response.citations, start=1):
                location = (
                    f"{citation.source} p.{citation.page}"
                    if citation.page is not None
                    else citation.source
                )
                score_text = f" score={citation.score:.4f}" if citation.score is not None else ""
                lines.append(f"{index}. {location} chunk={citation.chunk_id}{score_text}")
                lines.extend(_image_caption_lines(citation.image_captions, indent="   "))
        return "\n".join(lines).strip()

    lines = ["## Knowledge Hub Results", ""]
    for index, result in enumerate(response.results, start=1):
        source = result.metadata.get("source") or result.metadata.get("source_path") or "unknown"
        page = result.metadata.get("page")
        location = f"{source} p.{page}" if page is not None else str(source)
        score = result.best_score
        score_text = f" score={score:.4f}" if score is not None else ""
        lines.extend([f"{index}. {location}{score_text}", "", result.text])
        lines.extend(_image_caption_lines(result.metadata.get("image_captions"), indent="   "))
        lines.append("")
    return "\n".join(lines).strip()


def _image_caption_lines(value: object, *, indent: str) -> list[str]:
    if not isinstance(value, list) or not value:
        return []
    lines = [f"{indent}Image captions:"]
    for item in value:
        if not isinstance(item, dict):
            continue
        caption = str(item.get("caption", "")).strip()
        image_id = str(item.get("image_id", "")).strip()
        source_ref = str(item.get("source_ref", "")).strip()
        if not caption or not image_id or not source_ref:
            continue
        details = [f"image_id={image_id}", f"source_ref={source_ref}"]
        provider = item.get("provider")
        confidence = item.get("confidence")
        if provider:
            details.append(f"provider={provider}")
        if confidence is not None:
            details.append(f"confidence={confidence}")
        lines.append(f"{indent}- {caption} ({', '.join(details)})")
    return lines if len(lines) > 1 else []


def _coerce_top_k(value: object, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("top_k must be an integer.")
    if value < 1:
        raise ValueError("top_k must be greater than or equal to 1.")
    return value


def _result(request_id: object, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def _error(request_id: object, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def run_messages(server: McpServer, messages: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [response for message in messages if (response := server.handle_message(message))]
