# 功能：实现阶段 E/G 最小 MCP JSON-RPC/Stdio Server 和 query_knowledge_hub 工具。
"""Minimal dependency-free MCP JSON-RPC server for stdio transport."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TextIO

from agent_mini.retrieval.pipeline import RetrievalPipeline, RetrievalResponse

JSONRPC_VERSION = "2.0"
PROTOCOL_VERSION = "2025-06-18"
TOOL_NAME = "query_knowledge_hub"
LIST_COLLECTIONS_TOOL_NAME = "list_collections"
GET_DOCUMENT_SUMMARY_TOOL_NAME = "get_document_summary"


class McpServer:
    """Handles MCP JSON-RPC methods and read-only knowledge hub tools."""

    def __init__(
        self,
        pipeline_factory: Callable[[], RetrievalPipeline],
        *,
        default_top_k: int = 5,
        default_collection: str = "default",
        list_documents_fn: Callable[[str | None], list[dict[str, Any]]] | None = None,
        get_document_fn: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        self._pipeline_factory = pipeline_factory
        self._pipeline: RetrievalPipeline | None = None
        self.default_top_k = default_top_k
        self.default_collection = default_collection
        self._list_documents_fn = list_documents_fn
        self._get_document_fn = get_document_fn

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
                return _result(
                    request_id,
                    {
                        "tools": [
                            _query_tool_schema(),
                            _list_collections_tool_schema(),
                            _get_document_summary_tool_schema(),
                        ]
                    },
                )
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
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object.")

        if name == TOOL_NAME:
            return self._call_query_tool(arguments)
        if name == LIST_COLLECTIONS_TOOL_NAME:
            return self._call_list_collections_tool(arguments)
        if name == GET_DOCUMENT_SUMMARY_TOOL_NAME:
            return self._call_get_document_summary_tool(arguments)
        raise ValueError(f"Unknown tool: {name}")

    def _call_query_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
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

    def _call_list_collections_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        include_documents = arguments.get("include_documents", True)
        if not isinstance(include_documents, bool):
            raise ValueError("include_documents must be a boolean.")

        documents = self._list_documents_fn(None) if self._list_documents_fn is not None else []
        grouped: dict[str, list[dict[str, Any]]] = {}
        for doc in documents:
            coll = str(doc.get("collection") or "default")
            grouped.setdefault(coll, []).append(doc)

        collections_payload: list[dict[str, Any]] = []
        for coll in sorted(grouped):
            items = grouped[coll]
            entry: dict[str, Any] = {
                "collection": coll,
                "document_count": len(items),
                "chunk_count": sum(int(item.get("chunk_count") or 0) for item in items),
            }
            if include_documents:
                entry["documents"] = [
                    {
                        "document_id": str(item.get("document_id", "")),
                        "filename": Path(str(item.get("source_path", ""))).name,
                        "chunk_count": int(item.get("chunk_count") or 0),
                    }
                    for item in items[:20]
                ]
            collections_payload.append(entry)

        structured = {
            "collection_count": len(collections_payload),
            "total_documents": len(documents),
            "total_chunks": sum(int(c["chunk_count"]) for c in collections_payload),
            "collections": collections_payload,
        }
        return {
            "content": [{"type": "text", "text": _format_collections_markdown(structured)}],
            "structuredContent": structured,
            "isError": False,
        }

    def _call_get_document_summary_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        document_id = arguments.get("document_id")
        source = arguments.get("source")
        collection = arguments.get("collection")
        max_chunks = _coerce_bounded_int(
            arguments.get("max_chunks"), default=2, minimum=1, maximum=5, name="max_chunks"
        )
        if document_id is not None and not isinstance(document_id, str):
            raise ValueError("document_id must be a string.")
        if source is not None and not isinstance(source, str):
            raise ValueError("source must be a string.")
        if collection is not None and not isinstance(collection, str):
            raise ValueError("collection must be a string.")

        clean_doc_id = (document_id or "").strip()
        clean_source = (source or "").strip()
        clean_collection = (collection or "").strip() or None
        if not clean_doc_id and not clean_source:
            raise ValueError("Either document_id or source must be provided.")

        resolved_doc_id = clean_doc_id
        if not resolved_doc_id and self._list_documents_fn is not None:
            candidates = self._list_documents_fn(clean_collection)
            target_lower = clean_source.lower()
            for item in candidates:
                src_path = str(item.get("source_path", ""))
                if src_path.lower() == target_lower or Path(src_path).name.lower() == target_lower:
                    resolved_doc_id = str(item.get("document_id", ""))
                    break

        detail = (
            self._get_document_fn(resolved_doc_id)
            if resolved_doc_id and self._get_document_fn is not None
            else None
        )
        if not detail:
            structured = {
                "found": False,
                "document_id": resolved_doc_id or None,
                "source": clean_source or None,
                "collection": clean_collection,
            }
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"## Document Summary\n\nDocument not found: "
                            f"`{clean_doc_id or clean_source}`."
                        ),
                    }
                ],
                "structuredContent": structured,
                "isError": False,
            }

        manifest = detail.get("manifest", {})
        chunks = detail.get("chunks", [])
        if not isinstance(manifest, dict):
            manifest = {}
        if not isinstance(chunks, list):
            chunks = []

        first_meta = chunks[0].get("metadata", {}) if chunks and isinstance(chunks[0], dict) else {}
        source_path = str(manifest.get("source_path", ""))
        excerpts = []
        for chunk in chunks[:max_chunks]:
            if not isinstance(chunk, dict):
                continue
            raw_text = str(chunk.get("text") or "").strip()
            snippet = raw_text[:360] + ("..." if len(raw_text) > 360 else "")
            meta = chunk.get("metadata", {}) if isinstance(chunk.get("metadata"), dict) else {}
            excerpts.append(
                {
                    "chunk_id": str(chunk.get("chunk_id", "")),
                    "page": meta.get("page"),
                    "text": snippet,
                }
            )

        structured = {
            "found": True,
            "document_id": str(manifest.get("document_id", resolved_doc_id)),
            "filename": Path(source_path).name if source_path else resolved_doc_id,
            "source_path": source_path,
            "collection": str(manifest.get("collection", "default")),
            "chunk_count": len(chunks),
            "page_count": first_meta.get("page_count") if isinstance(first_meta, dict) else None,
            "parser": first_meta.get("parser") if isinstance(first_meta, dict) else None,
            "excerpts": excerpts,
        }
        return {
            "content": [{"type": "text", "text": _format_document_summary_markdown(structured)}],
            "structuredContent": structured,
            "isError": False,
        }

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
        "description": "Query the local CiteLens knowledge hub and return citations.",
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


def _list_collections_tool_schema() -> dict[str, Any]:
    return {
        "name": LIST_COLLECTIONS_TOOL_NAME,
        "title": "List Collections",
        "description": (
            "List all indexed document collections with document counts and chunk counts."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_documents": {
                    "type": "boolean",
                    "description": "Whether to include document filenames under each collection.",
                },
            },
            "additionalProperties": False,
        },
    }


def _get_document_summary_tool_schema() -> dict[str, Any]:
    return {
        "name": GET_DOCUMENT_SUMMARY_TOOL_NAME,
        "title": "Get Document Summary",
        "description": (
            "Retrieve metadata and opening chunk excerpts for an indexed document by "
            "document_id or source filename."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {
                    "type": "string",
                    "description": "Indexed document SHA256 ID.",
                },
                "source": {
                    "type": "string",
                    "description": "Document filename (e.g. Hello_Algo_TS.pdf) or source path.",
                },
                "collection": {
                    "type": "string",
                    "description": "Optional collection filter when resolving by source.",
                },
                "max_chunks": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "description": "Number of opening chunks to preview (1-5, default 2).",
                },
            },
            "additionalProperties": False,
        },
    }


def _format_collections_markdown(structured: dict[str, Any]) -> str:
    collections = structured.get("collections", [])
    if not collections:
        return "## Indexed Collections\n\nNo indexed collections found."
    lines = [
        "## Indexed Collections",
        "",
        f"Total: **{structured['collection_count']}** collections, "
        f"**{structured['total_documents']}** documents, "
        f"**{structured['total_chunks']}** chunks.",
        "",
    ]
    for item in collections:
        lines.append(
            f"- **{item['collection']}**: {item['document_count']} docs, "
            f"{item['chunk_count']} chunks"
        )
        for doc in item.get("documents", []):
            lines.append(f"  - `{doc['filename']}` ({doc['chunk_count']} chunks)")
    return "\n".join(lines)


def _format_document_summary_markdown(structured: dict[str, Any]) -> str:
    lines = [
        f"## Document Summary: {structured['filename']}",
        "",
        f"- **Collection**: `{structured['collection']}`",
        f"- **Document ID**: `{structured['document_id']}`",
        f"- **Chunks**: {structured['chunk_count']}",
    ]
    if structured.get("page_count") is not None:
        lines.append(f"- **Pages**: {structured['page_count']}")
    if structured.get("parser"):
        lines.append(f"- **Parser**: `{structured['parser']}`")
    excerpts = structured.get("excerpts", [])
    if excerpts:
        lines.extend(["", "### Opening Excerpts", ""])
        for idx, ex in enumerate(excerpts, start=1):
            page_tag = f" (p.{ex['page']})" if ex.get("page") is not None else ""
            lines.extend([f"{idx}. `{ex['chunk_id']}`{page_tag}", "", str(ex["text"]), ""])
    return "\n".join(lines).strip()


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


def _coerce_bounded_int(
    value: object,
    *,
    default: int,
    minimum: int,
    maximum: int,
    name: str,
) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer.")
    if value < minimum or value > maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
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
