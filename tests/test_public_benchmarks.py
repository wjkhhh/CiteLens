# 功能：验证公开 PDF 基准目录、安全下载和本地格式转换。
from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request

import pytest

from agent_mini.evaluation.public_benchmarks import (
    FetchResponse,
    _AllowlistedRedirectHandler,
    convert_public_benchmark,
    fetch_public_benchmark,
    list_public_benchmarks,
)


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_catalog_exposes_only_the_three_approved_sources() -> None:
    catalog = list_public_benchmarks()

    assert [entry["name"] for entry in catalog] == [
        "financebench",
        "mmlongbench-doc",
        "olmocr-bench",
    ]
    assert all(str(entry["homepage"]).startswith("https://") for entry in catalog)


def test_convert_mmlongbench_creates_retrieval_and_manual_vision_files(tmp_path: Path) -> None:
    source = tmp_path / "source"
    document = source / "data" / "documents" / "report.pdf"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"%PDF-1.7\nfixture")
    (source / "data" / "samples.json").write_text(
        json.dumps(
            [
                {
                    "doc_id": "report.pdf",
                    "doc_type": "Research report",
                    "question": "What does the chart show?",
                    "answer": "42%",
                    "evidence_pages": "[3, 5]",
                    "evidence_sources": "['Chart']",
                    "answer_format": "Float",
                },
                {
                    "doc_id": "report.pdf",
                    "doc_type": "Research report",
                    "question": "What happened in 2030?",
                    "answer": "Not answerable",
                    "evidence_pages": "[]",
                    "evidence_sources": "[]",
                    "answer_format": "None",
                },
            ]
        ),
        encoding="utf-8",
    )

    summary = convert_public_benchmark(
        dataset="mmlongbench-doc",
        source_dir=source,
        output_dir=tmp_path / "normalized",
        limit=1,
    )

    golden = [
        json.loads(line)
        for line in (tmp_path / "normalized" / "retrieval-golden.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    review = json.loads(
        (tmp_path / "normalized" / "vision-review.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert summary == {
        "dataset": "mmlongbench-doc",
        "document_count": 1,
        "retrieval_case_count": 2,
        "vision_review_count": 1,
    }
    assert golden[0] == {
        "query": "What does the chart show?",
        "expected_chunk_ids": [],
        "expected_sources": [str(document)],
        "expected_evidence_texts": [],
        "expected_pages": [3, 5],
        "expected_answerable": True,
        "collection": "public-mmlongbench-doc",
    }
    assert golden[1]["expected_answerable"] is False
    assert review == {
        "case_id": "mmlongbench-doc-0001",
        "filename": "report.pdf",
        "evidence_pages": [3, 5],
        "evidence_sources": ["Chart"],
        "question": "What does the chart show?",
        "answer": "42%",
        "status": "needs_manual_concept_groups",
    }


def test_convert_financebench_uses_zero_based_evidence_without_changing_source(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    document = source / "pdfs" / "ACME_2024_10K.pdf"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"%PDF-1.7\nfixture")
    _write_jsonl(
        source / "data" / "financebench_open_source.jsonl",
        [
            {
                "financebench_id": 7,
                "question": "What was revenue?",
                "answer": "$10 million",
                "doc_name": "ACME_2024_10K",
                "evidence": [
                    {
                        "evidence_text": "Revenue was $10 million.",
                        "evidence_doc_name": "ACME_2024_10K",
                        "evidence_page_num": 4,
                        "evidence_text_full_page": "Revenue was $10 million.",
                    }
                ],
            }
        ],
    )
    _write_jsonl(
        source / "data" / "financebench_document_information.jsonl",
        [{"doc_name": "ACME_2024_10K", "doc_link": "https://example.invalid/acme"}],
    )

    summary = convert_public_benchmark(
        dataset="financebench",
        source_dir=source,
        output_dir=tmp_path / "normalized",
        limit=1,
    )

    golden = json.loads(
        (tmp_path / "normalized" / "retrieval-golden.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    review = json.loads(
        (tmp_path / "normalized" / "vision-review.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert summary["document_count"] == 1
    assert golden["expected_sources"] == [str(document)]
    assert golden["expected_evidence_texts"] == ["Revenue was $10 million."]
    assert golden["expected_pages"] == [5]
    assert golden["collection"] == "public-financebench"
    assert review["evidence_pages_zero_based"] == [4]
    assert review["filename"] == "ACME_2024_10K.pdf"


def test_convert_olmocr_preserves_machine_checkable_upstream_case(tmp_path: Path) -> None:
    source = tmp_path / "source"
    document = source / "bench_data" / "pdfs" / "tables" / "sample.pdf"
    document.parent.mkdir(parents=True)
    document.write_bytes(b"%PDF-1.7\nfixture")
    _write_jsonl(
        source / "bench_data" / "table_tests.jsonl",
        [
            {
                "pdf": "tables/sample.pdf",
                "id": "table-001",
                "type": "table",
                "cell": "Revenue",
            }
        ],
    )

    summary = convert_public_benchmark(
        dataset="olmocr-bench",
        source_dir=source,
        output_dir=tmp_path / "normalized",
        limit=1,
    )

    case = json.loads(
        (tmp_path / "normalized" / "parser-cases.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert summary == {
        "dataset": "olmocr-bench",
        "document_count": 1,
        "parser_case_count": 1,
    }
    assert case == {
        "case_id": "table-001",
        "source": str(document),
        "category": "table_tests",
        "type": "table",
        "upstream": {
            "pdf": "tables/sample.pdf",
            "id": "table-001",
            "type": "table",
            "cell": "Revenue",
        },
    }


def test_fetch_rejects_redirect_outside_official_hosts(tmp_path: Path) -> None:
    def redirected_fetcher(url: str, max_bytes: int) -> FetchResponse:
        return FetchResponse(b"[]", "https://evil.example/dataset.json")

    with pytest.raises(ValueError, match="approved host"):
        fetch_public_benchmark(
            dataset="mmlongbench-doc",
            output_dir=tmp_path,
            limit=1,
            max_total_bytes=1_000_000,
            fetcher=redirected_fetcher,
        )

    assert list(tmp_path.rglob("*")) == []


def test_http_transport_blocks_unapproved_redirect_before_following_it() -> None:
    handler = _AllowlistedRedirectHandler()

    with pytest.raises(ValueError, match="approved host"):
        handler.redirect_request(
            Request("https://huggingface.co/source"),
            None,
            302,
            "Found",
            {},
            "https://evil.example/object",
        )


def test_fetch_accepts_huggingface_official_xet_redirect(tmp_path: Path) -> None:
    annotations = {
        name: b'{"pdf":"arxiv_math/sample.pdf","id":"case-1","type":"math"}\n'
        if name == "arxiv_math.jsonl"
        else b""
        for name in (
            "arxiv_math.jsonl",
            "headers_footers.jsonl",
            "long_tiny_text.jsonl",
            "multi_column.jsonl",
            "old_scans.jsonl",
            "old_scans_math.jsonl",
            "table_tests.jsonl",
        )
    }

    def fetcher(url: str, max_bytes: int) -> FetchResponse:
        filename = url.rsplit("/", maxsplit=1)[-1]
        if filename.endswith(".jsonl"):
            return FetchResponse(annotations[filename], url)
        return FetchResponse(
            b"%PDF-1.7\nfixture",
            "https://us.aws.cdn.hf.co/xet-bridge-us/approved-object",
        )

    summary = fetch_public_benchmark(
        dataset="olmocr-bench",
        output_dir=tmp_path,
        limit=1,
        max_total_bytes=1_000_000,
        fetcher=fetcher,
    )

    assert summary["document_count"] == 1
    assert summary["parser_case_count"] == 1


def test_fetch_rejects_invalid_pdf_and_leaves_no_partial_file(tmp_path: Path) -> None:
    samples = json.dumps(
        [
            {
                "doc_id": "report.pdf",
                "question": "Question?",
                "answer": "Answer",
                "evidence_pages": "[1]",
                "evidence_sources": "['Chart']",
            }
        ]
    ).encode()

    def fetcher(url: str, max_bytes: int) -> FetchResponse:
        if url.endswith("samples.json"):
            return FetchResponse(samples, url)
        return FetchResponse(b"not a pdf", url)

    with pytest.raises(ValueError, match="PDF signature"):
        fetch_public_benchmark(
            dataset="mmlongbench-doc",
            output_dir=tmp_path,
            limit=1,
            max_total_bytes=1_000_000,
            fetcher=fetcher,
        )

    assert not list(tmp_path.rglob("*.part"))
    assert not list(tmp_path.rglob("*.pdf"))


def test_fetch_enforces_total_byte_limit_before_writing_pdf(tmp_path: Path) -> None:
    samples = json.dumps(
        [
            {
                "doc_id": "report.pdf",
                "question": "Question?",
                "answer": "Answer",
                "evidence_pages": "[1]",
                "evidence_sources": "['Chart']",
            }
        ]
    ).encode()

    def fetcher(url: str, max_bytes: int) -> FetchResponse:
        if url.endswith("samples.json"):
            return FetchResponse(samples, url)
        return FetchResponse(b"%PDF-1.7\n" + b"x" * 100, url)

    with pytest.raises(ValueError, match="download limit"):
        fetch_public_benchmark(
            dataset="mmlongbench-doc",
            output_dir=tmp_path,
            limit=1,
            max_total_bytes=len(samples) + 20,
            fetcher=fetcher,
        )

    assert not list(tmp_path.rglob("*.pdf"))


def test_fetch_writes_sha256_provenance_manifest(tmp_path: Path) -> None:
    samples = json.dumps(
        [
            {
                "doc_id": "report.pdf",
                "question": "Question?",
                "answer": "Answer",
                "evidence_pages": "[1]",
                "evidence_sources": "['Chart']",
            }
        ]
    ).encode()
    pdf = b"%PDF-1.7\nfixture"

    def fetcher(url: str, max_bytes: int) -> FetchResponse:
        return FetchResponse(samples if url.endswith("samples.json") else pdf, url)

    summary = fetch_public_benchmark(
        dataset="mmlongbench-doc",
        output_dir=tmp_path,
        limit=1,
        max_total_bytes=1_000_000,
        fetcher=fetcher,
    )

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert summary["downloaded_files"] == 2
    assert manifest["dataset"] == "mmlongbench-doc"
    assert manifest["revision"] == "main"
    assert [item["relative_path"] for item in manifest["files"]] == [
        "source/data/samples.json",
        "source/data/documents/report.pdf",
    ]
    assert manifest["files"][1]["final_host"] == "raw.githubusercontent.com"
    assert "final_url" not in manifest["files"][1]
    assert manifest["files"][1]["sha256"] == (
        "f581fc87f30296eff11777c3ce1b9a8b7077071ad8abedfcba317fef0c807224"
    )
