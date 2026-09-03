# 功能：受控获取公开 PDF 基准，并转换为项目现有检索与专项评测格式。
"""Public PDF benchmark catalog, secure downloader, and local converters."""

from __future__ import annotations

import ast
import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass(frozen=True)
class FetchResponse:
    content: bytes
    final_url: str


@dataclass(frozen=True)
class _BenchmarkSpec:
    name: str
    homepage: str
    revision: str
    license_notice: str


@dataclass(frozen=True)
class _Asset:
    relative_path: str
    url: str
    kind: str


_BENCHMARKS: dict[str, _BenchmarkSpec] = {
    "financebench": _BenchmarkSpec(
        name="financebench",
        homepage="https://github.com/patronus-ai/financebench",
        revision="main",
        license_notice="Review the upstream repository terms before redistribution.",
    ),
    "mmlongbench-doc": _BenchmarkSpec(
        name="mmlongbench-doc",
        homepage="https://github.com/mayubo2333/MMLongBench-Doc",
        revision="main",
        license_notice="Research and non-commercial use only; see the upstream notice.",
    ),
    "olmocr-bench": _BenchmarkSpec(
        name="olmocr-bench",
        homepage="https://huggingface.co/datasets/allenai/olmOCR-bench",
        revision="main",
        license_notice="Review the upstream dataset card and source-document terms.",
    ),
}

_APPROVED_HOSTS = {
    "api.github.com",
    "github.com",
    "raw.githubusercontent.com",
    "huggingface.co",
    "cdn-lfs.huggingface.co",
    "cdn-lfs.hf.co",
    "cdn-lfs-us-1.hf.co",
    "cas-bridge.xethub.hf.co",
    "us.aws.cdn.hf.co",
}
_OLMOCR_ANNOTATIONS = (
    "arxiv_math.jsonl",
    "headers_footers.jsonl",
    "long_tiny_text.jsonl",
    "multi_column.jsonl",
    "old_scans.jsonl",
    "old_scans_math.jsonl",
    "table_tests.jsonl",
)
_VISUAL_EVIDENCE_MARKERS = ("chart", "figure", "image", "table", "visual")


class _AllowlistedRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request | None:
        _validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def list_public_benchmarks() -> tuple[dict[str, str], ...]:
    return tuple(
        {
            "name": spec.name,
            "homepage": spec.homepage,
            "revision": spec.revision,
            "license_notice": spec.license_notice,
        }
        for spec in _BENCHMARKS.values()
    )


def fetch_public_benchmark(
    *,
    dataset: str,
    output_dir: str | Path,
    limit: int,
    max_total_bytes: int,
    fetcher: Callable[[str, int], FetchResponse] | None = None,
) -> dict[str, Any]:
    spec = _require_spec(dataset)
    _require_positive("limit", limit)
    _require_positive("max_total_bytes", max_total_bytes)
    root = Path(output_dir)
    get = fetcher or _fetch_https
    records: list[dict[str, Any]] = []
    used_bytes = 0

    def download(asset: _Asset) -> bytes:
        nonlocal used_bytes
        remaining = max_total_bytes - used_bytes
        if remaining <= 0:
            raise ValueError("Public benchmark download limit exceeded.")
        content, record = _download_asset(
            asset,
            root=root,
            max_bytes=remaining,
            fetcher=get,
        )
        used_bytes += len(content)
        records.append(record)
        return content

    if dataset == "mmlongbench-doc":
        samples = download(
            _github_asset(
                "mayubo2333/MMLongBench-Doc",
                "data/samples.json",
                kind="json",
            )
        )
        rows = _load_json_array(samples, source="MMLongBench-Doc samples")
        document_names = _first_unique_strings(rows, "doc_id", limit)
        for name in document_names:
            _require_basename(name)
            download(
                _github_asset(
                    "mayubo2333/MMLongBench-Doc",
                    f"data/documents/{name}",
                    kind="pdf",
                )
            )
    elif dataset == "financebench":
        questions = download(
            _github_asset(
                "patronus-ai/financebench",
                "data/financebench_open_source.jsonl",
                kind="jsonl",
            )
        )
        download(
            _github_asset(
                "patronus-ai/financebench",
                "data/financebench_document_information.jsonl",
                kind="jsonl",
            )
        )
        rows = _load_jsonl_bytes(questions, source="FinanceBench questions")
        document_names = _first_unique_strings(rows, "doc_name", limit)
        for name in document_names:
            filename = f"{name}.pdf"
            _require_basename(filename)
            download(
                _github_asset(
                    "patronus-ai/financebench",
                    f"pdfs/{filename}",
                    kind="pdf",
                )
            )
    else:
        annotation_rows: list[tuple[str, dict[str, Any]]] = []
        for filename in _OLMOCR_ANNOTATIONS:
            content = download(_huggingface_asset(f"bench_data/{filename}", kind="jsonl"))
            annotation_rows.extend(
                (filename, row) for row in _load_jsonl_bytes(content, source=f"olmOCR {filename}")
            )
        document_names = _round_robin_olmocr_documents(annotation_rows, limit)
        for name in document_names:
            _require_relative_path(name)
            download(_huggingface_asset(f"bench_data/pdfs/{name}", kind="pdf"))

    conversion = convert_public_benchmark(
        dataset=dataset,
        source_dir=root / "source",
        output_dir=root,
        limit=limit,
    )
    manifest = {
        "dataset": spec.name,
        "homepage": spec.homepage,
        "revision": spec.revision,
        "license_notice": spec.license_notice,
        "files": records,
    }
    _write_json(root / "manifest.json", manifest)
    return {
        **conversion,
        "downloaded_files": len(records),
        "downloaded_bytes": used_bytes,
        "manifest": str(root / "manifest.json"),
    }


def convert_public_benchmark(
    *,
    dataset: str,
    source_dir: str | Path,
    output_dir: str | Path,
    limit: int,
) -> dict[str, Any]:
    _require_spec(dataset)
    _require_positive("limit", limit)
    source = Path(source_dir)
    output = Path(output_dir)
    if dataset == "mmlongbench-doc":
        return _convert_mmlongbench(source, output, limit)
    if dataset == "financebench":
        return _convert_financebench(source, output, limit)
    return _convert_olmocr(source, output, limit)


def _convert_mmlongbench(source: Path, output: Path, limit: int) -> dict[str, Any]:
    samples_path = source / "data" / "samples.json"
    rows = json.loads(samples_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("MMLongBench-Doc samples must be a JSON array.")
    selected = _select_existing_documents(
        rows,
        key="doc_id",
        pdf_root=source / "data" / "documents",
        limit=limit,
    )
    selected_names = set(selected)
    retrieval: list[dict[str, Any]] = []
    vision_review: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or row.get("doc_id") not in selected_names:
            continue
        filename = str(row["doc_id"])
        question = _require_non_empty_string(row.get("question"), "question")
        answer = _require_non_empty_string(row.get("answer"), "answer")
        evidence_pages = _coerce_list(row.get("evidence_pages", []))
        evidence_sources = [str(item) for item in _coerce_list(row.get("evidence_sources", []))]
        retrieval.append(
            _retrieval_case(
                question=question,
                sources=[source / "data" / "documents" / filename],
                evidence_texts=[],
                pages=[int(item) for item in evidence_pages],
                answerable=not _is_not_answerable(answer),
                collection="public-mmlongbench-doc",
            )
        )
        if _has_visual_evidence(evidence_sources):
            vision_review.append(
                {
                    "case_id": f"mmlongbench-doc-{len(vision_review) + 1:04d}",
                    "filename": filename,
                    "evidence_pages": evidence_pages,
                    "evidence_sources": evidence_sources,
                    "question": question,
                    "answer": answer,
                    "status": "needs_manual_concept_groups",
                }
            )
    _write_jsonl(output / "retrieval-golden.jsonl", retrieval)
    _write_jsonl(output / "vision-review.jsonl", vision_review)
    _write_ingest_manifest(output, "mmlongbench-doc", source / "data" / "documents", selected)
    return {
        "dataset": "mmlongbench-doc",
        "document_count": len(selected),
        "retrieval_case_count": len(retrieval),
        "vision_review_count": len(vision_review),
    }


def _convert_financebench(source: Path, output: Path, limit: int) -> dict[str, Any]:
    rows = _read_jsonl(source / "data" / "financebench_open_source.jsonl")
    selected = _select_existing_documents(
        rows,
        key="doc_name",
        pdf_root=source / "pdfs",
        limit=limit,
        suffix=".pdf",
    )
    selected_names = set(selected)
    retrieval: list[dict[str, Any]] = []
    vision_review: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("doc_name", "")) not in selected_names:
            continue
        question = _require_non_empty_string(row.get("question"), "question")
        answer = _require_non_empty_string(row.get("answer"), "answer")
        evidence = row.get("evidence", [])
        if not isinstance(evidence, list):
            raise ValueError("FinanceBench evidence must be a list.")
        evidence_names = _finance_evidence_names(evidence, str(row["doc_name"]))
        sources = [source / "pdfs" / f"{name}.pdf" for name in evidence_names]
        evidence_texts = [
            str(item["evidence_text"]).strip()
            for item in evidence
            if isinstance(item, dict)
            and isinstance(item.get("evidence_text"), str)
            and str(item["evidence_text"]).strip()
        ]
        pages = [
            item["evidence_page_num"]
            for item in evidence
            if isinstance(item, dict)
            and isinstance(item.get("evidence_page_num"), int)
            and not isinstance(item.get("evidence_page_num"), bool)
        ]
        retrieval.append(
            _retrieval_case(
                question=question,
                sources=sources,
                evidence_texts=evidence_texts,
                pages=[page + 1 for page in pages],
                answerable=not _is_not_answerable(answer),
                collection="public-financebench",
            )
        )
        vision_review.append(
            {
                "case_id": f"financebench-{row.get('financebench_id', len(vision_review) + 1)}",
                "filename": f"{row['doc_name']}.pdf",
                "evidence_pages_zero_based": pages,
                "question": question,
                "answer": answer,
                "status": "needs_manual_concept_groups",
            }
        )
    _write_jsonl(output / "retrieval-golden.jsonl", retrieval)
    _write_jsonl(output / "vision-review.jsonl", vision_review)
    _write_ingest_manifest(
        output,
        "financebench",
        source / "pdfs",
        [f"{name}.pdf" for name in selected],
    )
    return {
        "dataset": "financebench",
        "document_count": len(selected),
        "retrieval_case_count": len(retrieval),
        "vision_review_count": len(vision_review),
    }


def _convert_olmocr(source: Path, output: Path, limit: int) -> dict[str, Any]:
    annotation_rows: list[tuple[str, dict[str, Any]]] = []
    for path in sorted((source / "bench_data").glob("*.jsonl")):
        annotation_rows.extend((path.stem, row) for row in _read_jsonl(path))
    selected = _select_existing_olmocr_documents(source, annotation_rows, limit)
    selected_names = set(selected)
    cases: list[dict[str, Any]] = []
    for category, row in annotation_rows:
        pdf = row.get("pdf")
        if not isinstance(pdf, str) or pdf not in selected_names:
            continue
        cases.append(
            {
                "case_id": str(row.get("id", f"olmocr-{len(cases) + 1:04d}")),
                "source": str(source / "bench_data" / "pdfs" / Path(pdf)),
                "category": category,
                "type": str(row.get("type", "unknown")),
                "upstream": row,
            }
        )
    _write_jsonl(output / "parser-cases.jsonl", cases)
    _write_ingest_manifest(output, "olmocr-bench", source / "bench_data" / "pdfs", selected)
    return {
        "dataset": "olmocr-bench",
        "document_count": len(selected),
        "parser_case_count": len(cases),
    }


def _github_asset(repo: str, path: str, *, kind: str) -> _Asset:
    return _Asset(
        relative_path=f"source/{path}",
        url=f"https://raw.githubusercontent.com/{repo}/main/{path}",
        kind=kind,
    )


def _huggingface_asset(path: str, *, kind: str) -> _Asset:
    return _Asset(
        relative_path=f"source/{path}",
        url=f"https://huggingface.co/datasets/allenai/olmOCR-bench/resolve/main/{path}",
        kind=kind,
    )


def _download_asset(
    asset: _Asset,
    *,
    root: Path,
    max_bytes: int,
    fetcher: Callable[[str, int], FetchResponse],
) -> tuple[bytes, dict[str, Any]]:
    _validate_public_url(asset.url)
    response = fetcher(asset.url, max_bytes)
    _validate_public_url(response.final_url)
    if len(response.content) > max_bytes:
        raise ValueError("Public benchmark download limit exceeded.")
    if asset.kind == "pdf" and not response.content.startswith(b"%PDF-"):
        raise ValueError("Downloaded asset has an invalid PDF signature.")
    destination = _safe_destination(root, asset.relative_path)
    digest = hashlib.sha256(response.content).hexdigest()
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
            raise FileExistsError("Existing benchmark file differs from the downloaded asset.")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(destination.name + ".part")
        try:
            partial.write_bytes(response.content)
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)
    return response.content, {
        "relative_path": asset.relative_path,
        "url": asset.url,
        "final_host": urlparse(response.final_url).hostname,
        "sha256": digest,
        "size_bytes": len(response.content),
    }


def _fetch_https(url: str, max_bytes: int) -> FetchResponse:
    request = Request(url, headers={"User-Agent": "agent-mini-public-benchmark/0.1"})
    opener = build_opener(_AllowlistedRedirectHandler())
    with opener.open(request, timeout=60) as response:
        content = response.read(max_bytes + 1)
        final_url = response.geturl()
    if len(content) > max_bytes:
        raise ValueError("Public benchmark download limit exceeded.")
    return FetchResponse(content=content, final_url=final_url)


def _validate_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in _APPROVED_HOSTS:
        raise ValueError("Public benchmark URL must use an approved host.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Public benchmark URL must use an approved host.")


def _safe_destination(root: Path, relative_path: str) -> Path:
    relative = _require_relative_path(relative_path)
    resolved_root = root.resolve()
    destination = (resolved_root / Path(*relative.parts)).resolve()
    if not destination.is_relative_to(resolved_root):
        raise ValueError("Benchmark asset path escapes the output directory.")
    return destination


def _require_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError("Benchmark asset path must be relative and normalized.")
    return path


def _require_basename(value: str) -> None:
    path = PurePosixPath(value)
    if path.name != value or value in ("", ".", ".."):
        raise ValueError("Benchmark document name must be a basename.")


def _require_spec(dataset: str) -> _BenchmarkSpec:
    try:
        return _BENCHMARKS[dataset]
    except KeyError as exc:
        raise ValueError("Unsupported public benchmark dataset.") from exc


def _require_positive(name: str, value: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")


def _load_json_array(content: bytes, *, source: str) -> list[dict[str, Any]]:
    try:
        payload = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{source} is not valid UTF-8 JSON.") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise ValueError(f"{source} must contain a JSON array of objects.")
    return payload


def _load_jsonl_bytes(content: bytes, *, source: str) -> list[dict[str, Any]]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{source} is not valid UTF-8 JSONL.") from exc
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source} line {line_number} is invalid JSON.") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{source} line {line_number} must be an object.")
        rows.append(row)
    return rows


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return _load_jsonl_bytes(path.read_bytes(), source=path.name)


def _first_unique_strings(rows: Iterable[dict[str, Any]], key: str, limit: int) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Public benchmark row has invalid {key}.")
        value = value.strip()
        if value in seen:
            continue
        seen.add(value)
        values.append(value)
        if len(values) == limit:
            break
    if not values:
        raise ValueError("Public benchmark contains no documents.")
    return values


def _select_existing_documents(
    rows: Iterable[dict[str, Any]],
    *,
    key: str,
    pdf_root: Path,
    limit: int,
    suffix: str = "",
) -> list[str]:
    selected: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Public benchmark rows must be objects.")
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Public benchmark row has invalid {key}.")
        value = value.strip()
        filename = value + suffix
        _require_basename(filename)
        if value in seen or not (pdf_root / filename).is_file():
            continue
        seen.add(value)
        selected.append(value)
        if len(selected) == limit:
            break
    if not selected:
        raise ValueError("No matching PDF documents were found in the public benchmark source.")
    return selected


def _round_robin_olmocr_documents(
    rows: Iterable[tuple[str, dict[str, Any]]], limit: int
) -> list[str]:
    grouped: dict[str, list[str]] = {}
    for filename, row in rows:
        pdf = row.get("pdf")
        if not isinstance(pdf, str) or not pdf.strip():
            raise ValueError("olmOCR benchmark row has invalid pdf.")
        _require_relative_path(pdf)
        bucket = grouped.setdefault(filename, [])
        if pdf not in bucket:
            bucket.append(pdf)
    selected: list[str] = []
    index = 0
    while len(selected) < limit:
        added = False
        for filename in _OLMOCR_ANNOTATIONS:
            bucket = grouped.get(filename, [])
            if index < len(bucket) and bucket[index] not in selected:
                selected.append(bucket[index])
                added = True
                if len(selected) == limit:
                    return selected
        if not added:
            break
        index += 1
    if not selected:
        raise ValueError("olmOCR benchmark contains no documents.")
    return selected


def _select_existing_olmocr_documents(
    source: Path,
    rows: list[tuple[str, dict[str, Any]]],
    limit: int,
) -> list[str]:
    candidates = _round_robin_olmocr_documents(
        [(f"{category}.jsonl", row) for category, row in rows],
        max(limit, len(rows)),
    )
    selected = [
        item for item in candidates if (source / "bench_data" / "pdfs" / Path(item)).is_file()
    ][:limit]
    if not selected:
        raise ValueError("No matching PDF documents were found in the olmOCR source.")
    return selected


def _coerce_list(value: object) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = ast.literal_eval(value)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("Benchmark list field is invalid.") from exc
        if isinstance(parsed, list):
            return parsed
    raise ValueError("Benchmark list field is invalid.")


def _require_non_empty_string(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Public benchmark row has invalid {field}.")
    return value.strip()


def _is_not_answerable(answer: str) -> bool:
    return answer.casefold() in {"not answerable", "unanswerable"}


def _has_visual_evidence(evidence_sources: Iterable[str]) -> bool:
    return any(
        marker in source.casefold()
        for source in evidence_sources
        for marker in _VISUAL_EVIDENCE_MARKERS
    )


def _finance_evidence_names(evidence: list[Any], fallback: str) -> list[str]:
    names: list[str] = []
    for item in evidence:
        if not isinstance(item, dict):
            raise ValueError("FinanceBench evidence entries must be objects.")
        name = item.get("evidence_doc_name", fallback)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("FinanceBench evidence_doc_name is invalid.")
        name = name.strip()
        _require_basename(f"{name}.pdf")
        if name not in names:
            names.append(name)
    return names or [fallback]


def _retrieval_case(
    *,
    question: str,
    sources: Iterable[Path],
    evidence_texts: Iterable[str],
    pages: Iterable[int],
    answerable: bool,
    collection: str,
) -> dict[str, Any]:
    return {
        "query": question,
        "expected_chunk_ids": [],
        "expected_sources": [str(path) for path in sources],
        "expected_evidence_texts": list(evidence_texts),
        "expected_pages": list(pages),
        "expected_answerable": answerable,
        "collection": collection,
    }


def _write_ingest_manifest(
    output: Path,
    dataset: str,
    pdf_root: Path,
    filenames: Iterable[str],
) -> None:
    _write_jsonl(
        output / "ingest-manifest.jsonl",
        [
            {
                "dataset": dataset,
                "source": str(pdf_root / Path(filename)),
                "collection": f"public-{dataset}",
            }
            for filename in filenames
        ],
    )


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    _write_text(path, content)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    _write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    try:
        partial.write_text(content, encoding="utf-8")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
