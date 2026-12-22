# 功能：实现 CiteLens MCP Server，提供只读检索与上下文工具、Resources 和 Prompts 原语。
"""Minimal dependency-free MCP JSON-RPC server for stdio transport."""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import unquote

from agent_mini.retrieval.pipeline import RetrievalPipeline, RetrievalResponse

JSONRPC_VERSION = "2.0"
PROTOCOL_VERSION = "2025-06-18"
RESOURCE_NOT_FOUND_CODE = -32002
PAGE_MARKER_RE = re.compile(r"<!--\s*page:\s*\d+\s*-->\s*", re.IGNORECASE)

TOOL_NAME = "query_knowledge_hub"
LIST_COLLECTIONS_TOOL_NAME = "list_collections"
GET_DOCUMENT_SUMMARY_TOOL_NAME = "get_document_summary"
GET_CHUNK_CONTEXT_TOOL_NAME = "get_chunk_context"
GET_DOCUMENT_PAGES_TOOL_NAME = "get_document_pages"

COLLECTIONS_RESOURCE_URI = "citelens://collections"
DOC_RESOURCE_PREFIX = "citelens://documents/"
MAX_PAGES_PER_READ = 5


class _ResourceNotFoundError(Exception):
    """Internal sentinel mapped to MCP JSON-RPC -32002 error."""


class McpServer:
    """Handles MCP JSON-RPC methods for read-only tools, resources, and prompts."""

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
                            _get_chunk_context_tool_schema(),
                            _get_document_pages_tool_schema(),
                        ]
                    },
                )
            if method == "tools/call":
                return _result(request_id, self._call_tool(params))
            if method == "resources/list":
                return _result(request_id, self._list_resources())
            if method == "resources/templates/list":
                return _result(request_id, self._list_resource_templates())
            if method == "resources/read":
                return _result(request_id, self._read_resource(params))
            if method == "prompts/list":
                return _result(request_id, self._list_prompts())
            if method == "prompts/get":
                return _result(request_id, self._get_prompt(params))
            return _error(request_id, -32601, f"Method not found: {method}")
        except _ResourceNotFoundError as exc:
            return _error(request_id, RESOURCE_NOT_FOUND_CODE, str(exc))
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
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            "serverInfo": {"name": "agent-mini", "version": "0.1.0"},
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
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
        if name == GET_CHUNK_CONTEXT_TOOL_NAME:
            return self._call_get_chunk_context_tool(arguments)
        if name == GET_DOCUMENT_PAGES_TOOL_NAME:
            return self._call_get_document_pages_tool(arguments)
        raise ValueError(f"Unknown tool: {name}")

    def _call_query_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a non-empty string.")

        top_k = _coerce_top_k(arguments.get("top_k"), self.default_top_k)
        has_explicit_collection = "collection" in arguments and arguments.get("collection")
        collection = arguments.get("collection", self.default_collection)
        if collection is not None and not isinstance(collection, str):
            raise ValueError("collection must be a string when provided.")

        source = arguments.get("source")
        if source is not None and not isinstance(source, str):
            raise ValueError("source must be a string when provided.")
        document_id = arguments.get("document_id")
        if document_id is not None and not isinstance(document_id, str):
            raise ValueError("document_id must be a string when provided.")

        clean_source = (source or "").strip() or None
        clean_doc_id = (document_id or "").strip() or None
        clean_collection = (collection or "").strip() or None

        if clean_source is None and clean_doc_id is None:
            response = self._pipeline_instance.query(
                query.strip(),
                top_k=top_k,
                collection=clean_collection,
            )
            return _tool_result(response)

        resolved_source = clean_source
        effective_collection = clean_collection if has_explicit_collection else None
        matched_doc = self._find_document_entry(
            document_id=clean_doc_id,
            source=clean_source,
            collection=effective_collection,
        )
        if matched_doc is not None:
            resolved_source = str(matched_doc.get("source_path") or "") or resolved_source
            if not has_explicit_collection:
                doc_coll = str(matched_doc.get("collection") or "").strip()
                effective_collection = doc_coll or None
        elif clean_doc_id is not None:
            not_found = RetrievalResponse(
                query=query.strip(),
                answerable=False,
                results=[],
                citations=[],
                no_answer_reason="document_not_found",
            )
            return _tool_result(not_found)

        response = self._pipeline_instance.query(
            query.strip(),
            top_k=top_k,
            collection=effective_collection,
            source=resolved_source,
        )
        return _tool_result(response)

    def _call_list_collections_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        include_documents = arguments.get("include_documents", True)
        if not isinstance(include_documents, bool):
            raise ValueError("include_documents must be a boolean.")
        structured = self._build_collections_summary(include_documents=include_documents)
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

        resolved_doc_id = self._resolve_document_id(
            document_id=clean_doc_id or None,
            source=clean_source or None,
            collection=clean_collection,
        )
        detail = self._load_document_detail(resolved_doc_id)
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

        structured = _build_document_summary_payload(
            detail, fallback_doc_id=resolved_doc_id or "", max_chunks=max_chunks
        )
        return {
            "content": [{"type": "text", "text": _format_document_summary_markdown(structured)}],
            "structuredContent": structured,
            "isError": False,
        }

    def _call_get_chunk_context_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        chunk_id = arguments.get("chunk_id")
        if not isinstance(chunk_id, str) or not chunk_id.strip():
            raise ValueError("chunk_id must be a non-empty string.")
        document_id = arguments.get("document_id")
        if document_id is not None and not isinstance(document_id, str):
            raise ValueError("document_id must be a string.")
        window = _coerce_bounded_int(
            arguments.get("window"), default=1, minimum=1, maximum=3, name="window"
        )

        clean_chunk_id = chunk_id.strip()
        clean_doc_id = (document_id or "").strip() or None
        resolved_doc_id = self._resolve_doc_id_for_chunk(clean_chunk_id, hint_doc_id=clean_doc_id)
        detail = self._load_document_detail(resolved_doc_id)
        if not detail:
            structured = {
                "found": False,
                "chunk_id": clean_chunk_id,
                "document_id": resolved_doc_id,
            }
            return {
                "content": [
                    {
                        "type": "text",
                        "text": f"## Chunk Context\n\nChunk not found: `{clean_chunk_id}`.",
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

        target_index = next(
            (
                idx
                for idx, item in enumerate(chunks)
                if isinstance(item, dict) and str(item.get("chunk_id", "")) == clean_chunk_id
            ),
            None,
        )
        if target_index is None:
            structured = {
                "found": False,
                "chunk_id": clean_chunk_id,
                "document_id": str(manifest.get("document_id", resolved_doc_id or "")),
            }
            return {
                "content": [
                    {
                        "type": "text",
                        "text": f"## Chunk Context\n\nChunk not found: `{clean_chunk_id}`.",
                    }
                ],
                "structuredContent": structured,
                "isError": False,
            }

        start_idx = max(0, target_index - window)
        end_idx = min(len(chunks), target_index + window + 1)
        source_path = str(manifest.get("source_path", ""))
        context_chunks: list[dict[str, Any]] = []
        for idx in range(start_idx, end_idx):
            item = chunks[idx]
            if not isinstance(item, dict):
                continue
            meta = item.get("metadata", {}) if isinstance(item.get("metadata"), dict) else {}
            context_chunks.append(
                {
                    "chunk_id": str(item.get("chunk_id", "")),
                    "chunk_index": idx,
                    "is_target": idx == target_index,
                    "page": meta.get("page"),
                    "pages": _extract_chunk_pages(meta),
                    "text": _clean_chunk_text(item.get("text")),
                }
            )

        structured = {
            "found": True,
            "chunk_id": clean_chunk_id,
            "document_id": str(manifest.get("document_id", resolved_doc_id or "")),
            "filename": Path(source_path).name if source_path else (resolved_doc_id or ""),
            "collection": str(manifest.get("collection", "default")),
            "window": window,
            "target_index": target_index,
            "total_chunks": len(chunks),
            "has_prev": start_idx > 0,
            "has_next": end_idx < len(chunks),
            "chunks": context_chunks,
        }
        return {
            "content": [{"type": "text", "text": _format_chunk_context_markdown(structured)}],
            "structuredContent": structured,
            "isError": False,
        }

    def _call_get_document_pages_tool(self, arguments: dict[str, Any]) -> dict[str, Any]:
        document_id = arguments.get("document_id")
        source = arguments.get("source")
        collection = arguments.get("collection")
        if document_id is not None and not isinstance(document_id, str):
            raise ValueError("document_id must be a string.")
        if source is not None and not isinstance(source, str):
            raise ValueError("source must be a string.")
        if collection is not None and not isinstance(collection, str):
            raise ValueError("collection must be a string.")

        start_page = _coerce_positive_int(arguments.get("start_page"), name="start_page")
        raw_end_page = arguments.get("end_page")
        end_page = (
            start_page
            if raw_end_page is None
            else _coerce_positive_int(raw_end_page, name="end_page")
        )
        if end_page < start_page:
            raise ValueError("end_page must be greater than or equal to start_page.")
        if end_page - start_page + 1 > MAX_PAGES_PER_READ:
            raise ValueError(
                f"Requested page range exceeds maximum of {MAX_PAGES_PER_READ} pages per call."
            )

        clean_doc_id = (document_id or "").strip()
        clean_source = (source or "").strip()
        clean_collection = (collection or "").strip() or None
        if not clean_doc_id and not clean_source:
            raise ValueError("Either document_id or source must be provided.")

        resolved_doc_id = self._resolve_document_id(
            document_id=clean_doc_id or None,
            source=clean_source or None,
            collection=clean_collection,
        )
        detail = self._load_document_detail(resolved_doc_id)
        if not detail:
            structured = {
                "found": False,
                "document_id": resolved_doc_id or None,
                "source": clean_source or None,
                "collection": clean_collection,
                "start_page": start_page,
                "end_page": end_page,
            }
            return {
                "content": [
                    {
                        "type": "text",
                        "text": (
                            f"## Document Pages\n\nDocument not found: "
                            f"`{clean_doc_id or clean_source}`."
                        ),
                    }
                ],
                "structuredContent": structured,
                "isError": False,
            }

        structured = _build_document_pages_payload(
            detail,
            fallback_doc_id=resolved_doc_id or "",
            start_page=start_page,
            end_page=end_page,
        )
        return {
            "content": [{"type": "text", "text": _format_document_pages_markdown(structured)}],
            "structuredContent": structured,
            "isError": False,
        }

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------
    def _list_resources(self) -> dict[str, Any]:
        resources: list[dict[str, Any]] = [
            {
                "uri": COLLECTIONS_RESOURCE_URI,
                "name": "collections",
                "title": "Indexed Knowledge Collections",
                "description": (
                    "Overview of all indexed collections with document and chunk counts."
                ),
                "mimeType": "text/markdown",
            }
        ]
        documents = self._list_documents_fn(None) if self._list_documents_fn is not None else []
        for doc in documents[:30]:
            doc_id = str(doc.get("document_id", "")).strip()
            if not doc_id:
                continue
            source_path = str(doc.get("source_path", ""))
            filename = Path(source_path).name if source_path else doc_id
            coll = str(doc.get("collection") or "default")
            chunk_count = int(doc.get("chunk_count") or 0)
            resources.append(
                {
                    "uri": f"{DOC_RESOURCE_PREFIX}{doc_id}",
                    "name": filename,
                    "title": f"{filename} ({coll})",
                    "description": (
                        f"Metadata and opening excerpts for {filename} "
                        f"in collection '{coll}' ({chunk_count} chunks)."
                    ),
                    "mimeType": "text/markdown",
                }
            )
        return {"resources": resources}

    def _list_resource_templates(self) -> dict[str, Any]:
        return {
            "resourceTemplates": [
                {
                    "uriTemplate": f"{DOC_RESOURCE_PREFIX}{{document_id}}",
                    "name": "document_summary",
                    "title": "Document Summary Resource",
                    "description": "Metadata and opening excerpts for an indexed document.",
                    "mimeType": "text/markdown",
                },
                {
                    "uriTemplate": f"{DOC_RESOURCE_PREFIX}{{document_id}}/page/{{page}}",
                    "name": "document_page",
                    "title": "Document Physical Page Resource",
                    "description": "Indexed text content of a 1-based physical page.",
                    "mimeType": "text/markdown",
                },
            ]
        }

    def _read_resource(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_uri = params.get("uri")
        if not isinstance(raw_uri, str) or not raw_uri.strip():
            raise ValueError("uri must be a non-empty string.")
        uri = raw_uri.strip()

        if uri == COLLECTIONS_RESOURCE_URI:
            structured = self._build_collections_summary(include_documents=True)
            return {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "text/markdown",
                        "text": _format_collections_markdown(structured),
                    }
                ]
            }

        if uri.startswith(DOC_RESOURCE_PREFIX):
            remainder = uri[len(DOC_RESOURCE_PREFIX) :]
            parts = [unquote(part) for part in remainder.split("/") if part]
            if len(parts) == 1:
                doc_id = parts[0]
                detail = self._load_document_detail(doc_id)
                if not detail:
                    raise _ResourceNotFoundError(f"Resource not found: {uri}")
                summary = _build_document_summary_payload(
                    detail, fallback_doc_id=doc_id, max_chunks=3
                )
                return {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": _format_document_summary_markdown(summary),
                        }
                    ]
                }
            if len(parts) == 3 and parts[1] == "page":
                doc_id, _, page_str = parts
                if not page_str.isdigit() or int(page_str) < 1:
                    raise ValueError("Resource page number must be a positive integer.")
                page_num = int(page_str)
                detail = self._load_document_detail(doc_id)
                if not detail:
                    raise _ResourceNotFoundError(f"Resource not found: {uri}")
                pages_payload = _build_document_pages_payload(
                    detail, fallback_doc_id=doc_id, start_page=page_num, end_page=page_num
                )
                return {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": _format_document_pages_markdown(pages_payload),
                        }
                    ]
                }

        raise _ResourceNotFoundError(f"Resource not found: {uri}")

    # ------------------------------------------------------------------
    # Prompts
    # ------------------------------------------------------------------
    def _list_prompts(self) -> dict[str, Any]:
        return {
            "prompts": [
                {
                    "name": "grounded_qa_with_citations",
                    "title": "Grounded Q&A With Citations",
                    "description": (
                        "Answer a question strictly from CiteLens documents with page-level "
                        "citations, expanding context when excerpts are truncated."
                    ),
                    "arguments": [
                        {
                            "name": "question",
                            "description": "The user question to answer from indexed documents.",
                            "required": True,
                        },
                        {
                            "name": "collection",
                            "description": "Optional collection name to scope retrieval.",
                            "required": False,
                        },
                    ],
                },
                {
                    "name": "compare_documents",
                    "title": "Compare Two Indexed Documents",
                    "description": (
                        "Compare two indexed documents on a topic using single-document retrieval "
                        "and page-level evidence verification."
                    ),
                    "arguments": [
                        {
                            "name": "topic",
                            "description": "The topic or question to compare across both files.",
                            "required": True,
                        },
                        {
                            "name": "doc_a",
                            "description": "First document filename or document_id.",
                            "required": True,
                        },
                        {
                            "name": "doc_b",
                            "description": "Second document filename or document_id.",
                            "required": True,
                        },
                    ],
                },
            ]
        }

    def _get_prompt(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Prompt name must be a non-empty string.")
        raw_args = params.get("arguments", {})
        if raw_args is None:
            raw_args = {}
        if not isinstance(raw_args, dict):
            raise ValueError("Prompt arguments must be an object.")

        if name == "grounded_qa_with_citations":
            question = _required_prompt_arg(raw_args, "question")
            collection = raw_args.get("collection")
            if collection is not None and not isinstance(collection, str):
                raise ValueError("collection must be a string when provided.")
            scope_line = (
                f"Restrict retrieval to collection `{collection.strip()}`."
                if isinstance(collection, str) and collection.strip()
                else "Check `list_collections` first if you need to narrow the search scope."
            )
            text = (
                "You are answering a question using the local CiteLens knowledge hub.\n\n"
                f"Question: {question}\n\n"
                "Workflow:\n"
                f"1. {scope_line}\n"
                "2. Call `query_knowledge_hub` to retrieve candidate passages.\n"
                "3. If a retrieved excerpt looks cut off mid-table, formula, or paragraph, call "
                "`get_chunk_context` or `get_document_pages` to inspect surrounding context.\n"
                "4. Answer strictly from retrieved evidence and cite every key claim as "
                "`[filename p.page]`.\n"
                "5. If `answerable` is false or evidence does not support the claim, explicitly "
                "state that the indexed documents do not contain enough information."
            )
            return {
                "description": "Grounded Q&A workflow with page-level citations and refusal guard.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }

        if name == "compare_documents":
            topic = _required_prompt_arg(raw_args, "topic")
            doc_a = _required_prompt_arg(raw_args, "doc_a")
            doc_b = _required_prompt_arg(raw_args, "doc_b")
            text = (
                "Compare the following two indexed documents in CiteLens "
                "on the specified topic.\n\n"
                f"- Topic: {topic}\n"
                f"- Document A: `{doc_a}`\n"
                f"- Document B: `{doc_b}`\n\n"
                "Workflow:\n"
                f'1. Call `query_knowledge_hub` with `source="{doc_a}"` for Document A.\n'
                f'2. Call `query_knowledge_hub` with `source="{doc_b}"` for Document B.\n'
                "3. Call `get_document_pages` whenever a full page or table context is needed.\n"
                "4. Present a concise Markdown comparison table summarizing similarities, "
                "differences, and gaps, with `[filename p.page]` citations for every claim."
            )
            return {
                "description": "Side-by-side comparison workflow across two indexed documents.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }

        raise ValueError(f"Unknown prompt: {name}")

    # ------------------------------------------------------------------
    # Shared Lookup Helpers
    # ------------------------------------------------------------------
    def _build_collections_summary(self, *, include_documents: bool) -> dict[str, Any]:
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

        return {
            "collection_count": len(collections_payload),
            "total_documents": len(documents),
            "total_chunks": sum(int(c["chunk_count"]) for c in collections_payload),
            "collections": collections_payload,
        }

    def _find_document_entry(
        self,
        *,
        document_id: str | None = None,
        source: str | None = None,
        collection: str | None = None,
    ) -> dict[str, Any] | None:
        if self._list_documents_fn is None:
            return None
        candidates = self._list_documents_fn(collection)
        if document_id:
            for item in candidates:
                if str(item.get("document_id", "")) == document_id:
                    return item
            if collection is not None:
                for item in self._list_documents_fn(None):
                    if str(item.get("document_id", "")) == document_id:
                        return item
        if source:
            target_lower = source.lower()
            for item in candidates:
                src_path = str(item.get("source_path", ""))
                if src_path.lower() == target_lower or Path(src_path).name.lower() == target_lower:
                    return item
        return None

    def _resolve_document_id(
        self,
        *,
        document_id: str | None = None,
        source: str | None = None,
        collection: str | None = None,
    ) -> str | None:
        if document_id:
            return document_id
        entry = self._find_document_entry(source=source, collection=collection)
        if entry is not None:
            return str(entry.get("document_id", "")) or None
        return None

    def _resolve_doc_id_for_chunk(
        self,
        chunk_id: str,
        *,
        hint_doc_id: str | None = None,
    ) -> str | None:
        if hint_doc_id:
            return hint_doc_id
        if self._list_documents_fn is None:
            if ":" in chunk_id:
                return chunk_id.rsplit(":", 1)[0]
            return None
        docs = self._list_documents_fn(None)
        if ":" in chunk_id:
            prefix = chunk_id.rsplit(":", 1)[0]
            for doc in docs:
                if str(doc.get("document_id", "")) == prefix:
                    return prefix
        for doc in docs:
            chunk_ids = doc.get("chunk_ids")
            if isinstance(chunk_ids, list) and chunk_id in chunk_ids:
                return str(doc.get("document_id", "")) or None
        if self._get_document_fn is not None:
            for doc in docs:
                doc_id = str(doc.get("document_id", ""))
                if not doc_id:
                    continue
                detail = self._get_document_fn(doc_id)
                chunks = detail.get("chunks", []) if isinstance(detail, dict) else []
                if any(
                    isinstance(c, dict) and str(c.get("chunk_id", "")) == chunk_id for c in chunks
                ):
                    return doc_id
        return None

    def _load_document_detail(self, document_id: str | None) -> dict[str, Any] | None:
        if not document_id or self._get_document_fn is None:
            return None
        return self._get_document_fn(document_id)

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
        "description": (
            "Query the local CiteLens knowledge hub with optional collection or single-document "
            "filtering and return citations."
        ),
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
                "source": {
                    "type": "string",
                    "description": (
                        "Optional single-document filter by filename (e.g. Hello_Algo_TS.pdf) "
                        "or source path."
                    ),
                },
                "document_id": {
                    "type": "string",
                    "description": "Optional single-document filter by indexed document SHA256 ID.",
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


def _get_chunk_context_tool_schema() -> dict[str, Any]:
    return {
        "name": GET_CHUNK_CONTEXT_TOOL_NAME,
        "title": "Get Chunk Context",
        "description": (
            "Expand surrounding chunks before and after a retrieved chunk_id to recover full "
            "context when an excerpt is truncated."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "chunk_id": {
                    "type": "string",
                    "description": "Target chunk_id returned by query_knowledge_hub.",
                },
                "window": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 3,
                    "description": (
                        "Number of neighboring chunks before and after (1-3, default 1)."
                    ),
                },
                "document_id": {
                    "type": "string",
                    "description": "Optional owning document_id hint to speed up lookup.",
                },
            },
            "required": ["chunk_id"],
            "additionalProperties": False,
        },
    }


def _get_document_pages_tool_schema() -> dict[str, Any]:
    return {
        "name": GET_DOCUMENT_PAGES_TOOL_NAME,
        "title": "Get Document Pages",
        "description": (
            "Read indexed text chunks from a specific 1-based physical page or small page range "
            "(up to 5 pages per call)."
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
                "start_page": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "1-based starting physical page number.",
                },
                "end_page": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Optional 1-based ending physical page number (defaults to start_page, "
                        "max 5 pages per call)."
                    ),
                },
            },
            "required": ["start_page"],
            "additionalProperties": False,
        },
    }


def _build_document_summary_payload(
    detail: dict[str, Any],
    *,
    fallback_doc_id: str,
    max_chunks: int,
) -> dict[str, Any]:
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
        raw_text = _clean_chunk_text(chunk.get("text"))
        snippet = raw_text[:360] + ("..." if len(raw_text) > 360 else "")
        meta = chunk.get("metadata", {}) if isinstance(chunk.get("metadata"), dict) else {}
        excerpts.append(
            {
                "chunk_id": str(chunk.get("chunk_id", "")),
                "page": meta.get("page"),
                "text": snippet,
            }
        )

    return {
        "found": True,
        "document_id": str(manifest.get("document_id", fallback_doc_id)),
        "filename": Path(source_path).name if source_path else fallback_doc_id,
        "source_path": source_path,
        "collection": str(manifest.get("collection", "default")),
        "chunk_count": len(chunks),
        "page_count": first_meta.get("page_count") if isinstance(first_meta, dict) else None,
        "parser": first_meta.get("parser") if isinstance(first_meta, dict) else None,
        "excerpts": excerpts,
    }


def _build_document_pages_payload(
    detail: dict[str, Any],
    *,
    fallback_doc_id: str,
    start_page: int,
    end_page: int,
) -> dict[str, Any]:
    manifest = detail.get("manifest", {})
    chunks = detail.get("chunks", [])
    if not isinstance(manifest, dict):
        manifest = {}
    if not isinstance(chunks, list):
        chunks = []

    first_meta = chunks[0].get("metadata", {}) if chunks and isinstance(chunks[0], dict) else {}
    source_path = str(manifest.get("source_path", ""))
    page_buckets: dict[int, list[dict[str, Any]]] = {
        page: [] for page in range(start_page, end_page + 1)
    }
    all_pages: set[int] = set()
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        meta = chunk.get("metadata", {}) if isinstance(chunk.get("metadata"), dict) else {}
        chunk_pages = _extract_chunk_pages(meta)
        all_pages.update(chunk_pages)
        matched = [p for p in chunk_pages if start_page <= p <= end_page]
        if not matched:
            continue
        item = {
            "chunk_id": str(chunk.get("chunk_id", "")),
            "page": meta.get("page"),
            "pages": chunk_pages,
            "text": _clean_chunk_text(chunk.get("text")),
        }
        for page_num in matched:
            page_buckets[page_num].append(item)

    pages_output = [
        {
            "page": page_num,
            "chunk_count": len(page_buckets[page_num]),
            "chunks": page_buckets[page_num],
        }
        for page_num in range(start_page, end_page + 1)
        if page_buckets[page_num]
    ]
    return {
        "found": True,
        "document_id": str(manifest.get("document_id", fallback_doc_id)),
        "filename": Path(source_path).name if source_path else fallback_doc_id,
        "collection": str(manifest.get("collection", "default")),
        "start_page": start_page,
        "end_page": end_page,
        "page_count": first_meta.get("page_count") if isinstance(first_meta, dict) else None,
        "min_indexed_page": min(all_pages) if all_pages else None,
        "max_indexed_page": max(all_pages) if all_pages else None,
        "matched_page_count": len(pages_output),
        "matched_chunk_count": sum(len(entry["chunks"]) for entry in pages_output),
        "pages": pages_output,
    }


def _extract_chunk_pages(metadata: dict[str, Any]) -> list[int]:
    pages: list[int] = []
    raw_pages = metadata.get("pages")
    if isinstance(raw_pages, list):
        for value in raw_pages:
            parsed = _try_parse_positive_int(value)
            if parsed is not None and parsed not in pages:
                pages.append(parsed)
    single = _try_parse_positive_int(metadata.get("page"))
    if single is not None and single not in pages:
        pages.append(single)
    return sorted(pages)


def _try_parse_positive_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 1 else None
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed >= 1 else None
    return None


def _clean_chunk_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return PAGE_MARKER_RE.sub("", value).strip()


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


def _format_chunk_context_markdown(structured: dict[str, Any]) -> str:
    lines = [
        f"## Chunk Context: {structured['filename']}",
        "",
        f"- **Target Chunk**: `{structured['chunk_id']}` "
        f"(#{structured['target_index'] + 1} / {structured['total_chunks']})",
        f"- **Collection**: `{structured['collection']}` · **Window**: ±{structured['window']}",
        "",
    ]
    for item in structured.get("chunks", []):
        role_tag = "**[Target]**" if item.get("is_target") else "[Neighbor]"
        page_tag = f" · p.{item['page']}" if item.get("page") is not None else ""
        lines.append(f"### {role_tag} `{item['chunk_id']}` (#{item['chunk_index'] + 1}{page_tag})")
        lines.append("")
        lines.append(str(item.get("text") or ""))
        lines.append("")
    return "\n".join(lines).strip()


def _format_document_pages_markdown(structured: dict[str, Any]) -> str:
    start_page = structured["start_page"]
    end_page = structured["end_page"]
    range_label = f"p.{start_page}" if start_page == end_page else f"p.{start_page}–{end_page}"
    lines = [
        f"## Document Pages: {structured['filename']} ({range_label})",
        "",
        f"- **Collection**: `{structured['collection']}`",
        f"- **Document ID**: `{structured['document_id']}`",
    ]
    if structured.get("page_count") is not None:
        lines.append(f"- **Total Pages**: {structured['page_count']}")

    pages = structured.get("pages", [])
    if not pages:
        min_p = structured.get("min_indexed_page")
        max_p = structured.get("max_indexed_page")
        hint = (
            f" (indexed page range: {min_p}–{max_p})"
            if min_p is not None and max_p is not None
            else ""
        )
        lines.extend(["", f"No indexed text found for {range_label}{hint}."])
        return "\n".join(lines).strip()

    for page_entry in pages:
        lines.extend(["", f"### Page {page_entry['page']}", ""])
        for chunk in page_entry["chunks"]:
            lines.append(f"#### `{chunk['chunk_id']}`")
            lines.append("")
            lines.append(str(chunk.get("text") or ""))
            lines.append("")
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


def _coerce_positive_int(value: object, *, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer.")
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


def _required_prompt_arg(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Prompt argument '{key}' must be a non-empty string.")
    return value.strip()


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
