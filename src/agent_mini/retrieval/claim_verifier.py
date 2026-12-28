# 功能：提供离线抽取式摘要构建与句级引证核验，输出可追溯至物理页与句段的核验报告。
from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agent_mini.core.text_tokens import tokenize_bilingual
from agent_mini.core.types import Citation, RetrievalResult

_PAGE_MARKER_RE = re.compile(r"<!--\s*page:\s*\d+\s*-->\s*", re.IGNORECASE)
_CITATION_TAG_RE = re.compile(r"\[(\d+)\]")
_LEADING_BULLET_RE = re.compile(r"^\s*(?:[-*•·]+|\d+[.)、])\s+")
_MARKDOWN_HEADING_RE = re.compile(r"^\s*#{1,6}\s*")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*$")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_NUMERIC_ANCHOR_RE = re.compile(r"\d+(?:\.\d+)?%|\d{2,}(?:\.\d+)?")
_UPPER_ENTITY_RE = re.compile(r"\b[A-Z][A-Z0-9_-]{2,}\b")
_CJK_CHAR_RE = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")
_TERMINAL_EN_SPLIT_RE = re.compile(r"(?<![A-Za-z0-9])(?<=[.!?])\s+(?=[A-Z\u4e00-\u9fff])")
_CN_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？；])(?:\s*(?:\[\d+\])+)?")


@dataclass(frozen=True)
class VerifiedClaim:
    """Single sentence/claim verified against retrieved evidence chunks."""

    index: int
    text: str
    status: str
    support_score: float
    cited_indices: list[int]
    matched_chunk_id: str | None
    matched_document_id: str | None
    matched_source_name: str | None
    matched_page: int | None
    matched_pages: list[int]
    evidence_snippet: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ClaimVerificationReport:
    """Sentence-level grounding report for an LLM or offline extractive answer."""

    answer_source: str
    method: str
    total_claims: int
    supported_count: int
    weak_count: int
    unsupported_count: int
    supported_ratio: float
    grounded_ratio: float
    elapsed_ms: float
    claims: list[VerifiedClaim]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["claims"] = [claim.to_dict() for claim in self.claims]
        return payload


@dataclass(frozen=True)
class _NormalizedEvidence:
    index: int
    chunk_id: str
    text: str
    clean_text: str
    document_id: str | None
    source_name: str
    page: int | None
    pages: list[int]
    score: float | None


def clean_evidence_text(text: str) -> str:
    """Remove HTML page markers and noisy table separators while keeping readable sentences."""
    stripped = _PAGE_MARKER_RE.sub(" ", text or "")
    lines: list[str] = []
    for raw_line in stripped.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw_line.strip()
        if not line or _TABLE_SEPARATOR_RE.match(line):
            continue
        line = _MARKDOWN_HEADING_RE.sub("", line).strip()
        if line:
            lines.append(_MULTI_SPACE_RE.sub(" ", line))
    return "\n".join(lines).strip()


def split_claims(text: str) -> list[str]:
    """Split an answer into clean factual claim sentences while preserving inline [k] citations."""
    if not text or not text.strip():
        return []

    raw_claims: list[str] = []
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for raw_line in normalized.split("\n"):
        line = raw_line.strip()
        if not line or _TABLE_SEPARATOR_RE.match(line):
            continue
        if re.fullmatch(r"#{1,6}\s+.*", line):
            continue
        line = _LEADING_BULLET_RE.sub("", line).strip()
        if not line:
            continue
        pieces = _split_line_sentences(line)
        for piece in pieces:
            cleaned = piece.strip()
            if len(_CITATION_TAG_RE.sub("", cleaned).strip()) < 6:
                continue
            raw_claims.append(cleaned)

    return raw_claims


def build_extractive_summary(
    query: str,
    results: Sequence[RetrievalResult | dict[str, Any]],
    citations: Sequence[Citation | dict[str, Any]] | None = None,
    *,
    max_sentences: int = 4,
    sub_queries: Sequence[str] | None = None,
) -> str:
    """Build a deterministic offline grounded summary citing top evidence chunks with [k]."""
    evidences = _normalize_evidences(results, citations)
    if not evidences or max_sentences <= 0:
        return ""

    query_groups = [q.strip() for q in (sub_queries or ()) if q and q.strip()]
    if not query_groups:
        query_groups = [query.strip()] if query.strip() else []

    candidates: list[dict[str, Any]] = []
    for ev in evidences:
        for sent in _extract_candidate_sentences(ev.clean_text):
            tokens = set(tokenize_bilingual(sent))
            if len(tokens) < 3:
                continue
            group_scores = [
                _query_sentence_score(q_text, sent, tokens, ev.index) for q_text in query_groups
            ]
            best_group_idx = max(range(len(group_scores)), key=lambda idx: group_scores[idx])
            candidates.append(
                {
                    "sentence": sent,
                    "tokens": tokens,
                    "evidence": ev,
                    "group_scores": group_scores,
                    "best_group": best_group_idx,
                    "best_score": max(group_scores) if group_scores else 0.0,
                }
            )

    if not candidates:
        fallback_lines: list[str] = []
        for ev in evidences[: min(2, max_sentences)]:
            snippet = _trim_snippet(ev.clean_text, max_chars=140)
            if snippet:
                fallback_lines.append(f"{snippet} [{ev.index}]")
        return "\n".join(fallback_lines)

    selected: list[dict[str, Any]] = []

    def _try_add(candidate: dict[str, Any]) -> bool:
        if len(selected) >= max_sentences:
            return False
        for existing in selected:
            if _jaccard(candidate["tokens"], existing["tokens"]) >= 0.68:
                return False
        selected.append(candidate)
        return True

    # Round 1: pick the best sentence for each sub-query to guarantee multi-hop coverage.
    if len(query_groups) > 1:
        for group_idx in range(len(query_groups)):
            ranked_for_group = sorted(
                candidates,
                key=lambda item: (item["group_scores"][group_idx], -item["evidence"].index),
                reverse=True,
            )
            for cand in ranked_for_group:
                if cand["group_scores"][group_idx] > 0 and _try_add(cand):
                    break

    # Round 2: ensure distinct retrieved sources get represented before repeating a single source.
    seen_sources = {item["evidence"].source_name for item in selected}
    ranked_overall = sorted(
        candidates,
        key=lambda item: (item["best_score"], -item["evidence"].index),
        reverse=True,
    )
    for cand in ranked_overall:
        if len(selected) >= max_sentences:
            break
        if cand["evidence"].source_name not in seen_sources and cand["best_score"] > 0:
            if _try_add(cand):
                seen_sources.add(cand["evidence"].source_name)

    # Round 3: fill remaining slots by highest query relevance.
    for cand in ranked_overall:
        if len(selected) >= max_sentences:
            break
        _try_add(cand)

    selected.sort(key=lambda item: item["evidence"].index)
    lines: list[str] = []
    for item in selected:
        sent = _ensure_sentence_ending(item["sentence"])
        lines.append(f"{sent} [{item['evidence'].index}]")
    return "\n".join(lines)


def verify_answer_claims(
    answer_text: str,
    results: Sequence[RetrievalResult | dict[str, Any]],
    citations: Sequence[Citation | dict[str, Any]] | None = None,
    *,
    answer_source: str = "llm",
) -> ClaimVerificationReport:
    """Verify each sentence in an answer against retrieved chunks and locate exact evidence."""
    started = time.perf_counter()
    claims_text = split_claims(answer_text)
    evidences = _normalize_evidences(results, citations)
    ev_by_index = {ev.index: ev for ev in evidences}

    verified: list[VerifiedClaim] = []
    supported_count = 0
    weak_count = 0
    unsupported_count = 0

    for claim_idx, raw_claim in enumerate(claims_text, start=1):
        cited_indices = sorted(
            {
                int(match.group(1))
                for match in _CITATION_TAG_RE.finditer(raw_claim)
                if match.group(1).isdigit()
            }
        )
        claim_body = _CITATION_TAG_RE.sub("", raw_claim).strip()
        scored_matches: list[tuple[float, _NormalizedEvidence, str, list[str], float]] = []
        for ev in evidences:
            score, snippet, missing_anchors, overlap_ratio = _score_claim_against_evidence(
                claim_body, ev.clean_text
            )
            scored_matches.append((score, ev, snippet, missing_anchors, overlap_ratio))

        best_match: tuple[float, _NormalizedEvidence, str, list[str], float] | None = None
        if scored_matches:
            scored_matches.sort(key=lambda item: (item[0], -item[1].index), reverse=True)
            overall_best = scored_matches[0]
            cited_candidates = [item for item in scored_matches if item[1].index in cited_indices]
            if cited_candidates:
                cited_best = cited_candidates[0]
                if cited_best[0] >= 0.32 and cited_best[0] + 0.16 >= overall_best[0]:
                    best_match = cited_best
                else:
                    best_match = overall_best
            else:
                best_match = overall_best

        if best_match is None:
            status = "unsupported"
            support_score = 0.0
            matched_ev = None
            snippet = None
            reason = "当前没有可用于交叉验证的检索原文。"
        else:
            support_score, matched_ev, snippet, missing_anchors, overlap_ratio = best_match
            if support_score >= 0.52 and not missing_anchors:
                status = "supported"
                page_hint = _format_page_hint(matched_ev.pages, matched_ev.page)
                reason = (
                    f"与《{matched_ev.source_name}》{page_hint}原文高度吻合"
                    f"（关键语义覆盖 {round(overlap_ratio * 100)}%）"
                )
            elif support_score >= 0.52 and missing_anchors:
                status = "weak"
                anchors_text = "、".join(missing_anchors[:3])
                reason = (
                    f"整体语义接近《{matched_ev.source_name}》，"
                    f"但关键数值/标识「{anchors_text}」未在原文片段中直接出现，建议复核"
                )
            elif support_score >= 0.28:
                status = "weak"
                page_hint = _format_page_hint(matched_ev.pages, matched_ev.page)
                if missing_anchors:
                    anchors_text = "、".join(missing_anchors[:3])
                    reason = (
                        f"在{page_hint}仅找到部分依据（覆盖 {round(overlap_ratio * 100)}%），"
                        f"且「{anchors_text}」缺少直接佐证"
                    )
                else:
                    reason = (
                        f"在《{matched_ev.source_name}》{page_hint}找到部分相关表述"
                        f"（覆盖 {round(overlap_ratio * 100)}%），建议点击核对上下文"
                    )
            else:
                status = "unsupported"
                if missing_anchors:
                    anchors_text = "、".join(missing_anchors[:3])
                    reason = f"未在引用原文中找到「{anchors_text}」等关键依据，疑似过度推断或幻觉"
                else:
                    reason = "与全部检索片段的原文重合度过低，缺少直接出处支撑，请谨慎采信"

            # Note citation index mismatch if explicitly cited chunk didn't match best chunk
            if (
                cited_indices
                and matched_ev is not None
                and matched_ev.index not in cited_indices
                and all(idx in ev_by_index for idx in cited_indices)
                and status == "supported"
            ):
                reason += f"（实际最佳出处为引用 [{matched_ev.index}]）"

        if status == "supported":
            supported_count += 1
        elif status == "weak":
            weak_count += 1
        else:
            unsupported_count += 1

        verified.append(
            VerifiedClaim(
                index=claim_idx,
                text=raw_claim,
                status=status,
                support_score=round(support_score, 3),
                cited_indices=cited_indices,
                matched_chunk_id=matched_ev.chunk_id if matched_ev else None,
                matched_document_id=matched_ev.document_id if matched_ev else None,
                matched_source_name=matched_ev.source_name if matched_ev else None,
                matched_page=matched_ev.page if matched_ev else None,
                matched_pages=list(matched_ev.pages) if matched_ev else [],
                evidence_snippet=snippet or None,
                reason=reason,
            )
        )

    total = len(verified)
    supported_ratio = round(supported_count / total, 4) if total else 0.0
    grounded_ratio = round((supported_count + 0.5 * weak_count) / total, 4) if total else 0.0
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return ClaimVerificationReport(
        answer_source=answer_source,
        method="deterministic_lexical_numeric_v1",
        total_claims=total,
        supported_count=supported_count,
        weak_count=weak_count,
        unsupported_count=unsupported_count,
        supported_ratio=supported_ratio,
        grounded_ratio=grounded_ratio,
        elapsed_ms=elapsed_ms,
        claims=verified,
    )


def _normalize_evidences(
    results: Sequence[RetrievalResult | dict[str, Any]],
    citations: Sequence[Citation | dict[str, Any]] | None,
) -> list[_NormalizedEvidence]:
    citation_order: dict[str, int] = {}
    citation_meta: dict[str, dict[str, Any]] = {}
    for idx, raw_cit in enumerate(citations or (), start=1):
        if isinstance(raw_cit, Citation):
            cid = raw_cit.chunk_id
            citation_order[cid] = idx
            citation_meta[cid] = {
                "source": raw_cit.source,
                "page": raw_cit.page,
            }
        elif isinstance(raw_cit, dict):
            cid = str(raw_cit.get("chunk_id", ""))
            if cid:
                citation_order[cid] = idx
                citation_meta[cid] = raw_cit

    normalized: list[_NormalizedEvidence] = []
    for pos, raw_res in enumerate(results, start=1):
        if isinstance(raw_res, RetrievalResult):
            chunk_id = raw_res.chunk_id
            text = raw_res.text
            meta = dict(raw_res.metadata)
            doc_id = meta.get("document_id")
            source = str(meta.get("source") or meta.get("source_path") or "")
            source_name = Path(source).name if source else "unknown"
            pages = _extract_pages(meta)
            page = pages[0] if pages else _coerce_page(meta.get("page"))
            score = raw_res.best_score
        else:
            chunk_id = str(raw_res.get("chunk_id", ""))
            text = str(raw_res.get("text", ""))
            meta = dict(raw_res.get("metadata") or {})
            doc_id = raw_res.get("document_id") or meta.get("document_id")
            source = str(meta.get("source") or meta.get("source_path") or "")
            source_name = str(
                raw_res.get("source_name") or (Path(source).name if source else "unknown")
            )
            raw_pages = raw_res.get("pages")
            pages = _extract_pages(
                {"pages": raw_pages, "page": raw_res.get("page", meta.get("page"))}
            )
            if not pages:
                pages = _extract_pages(meta)
            page = pages[0] if pages else _coerce_page(raw_res.get("page", meta.get("page")))
            score = raw_res.get("best_score")

        cit_info = citation_meta.get(chunk_id, {})
        if doc_id is None and cit_info.get("document_id"):
            doc_id = cit_info.get("document_id")
        if source_name == "unknown" and cit_info.get("source_name"):
            source_name = str(cit_info["source_name"])
        if not pages and cit_info.get("pages"):
            pages = _extract_pages({"pages": cit_info.get("pages"), "page": cit_info.get("page")})
            page = pages[0] if pages else page

        normalized.append(
            _NormalizedEvidence(
                index=citation_order.get(chunk_id, pos),
                chunk_id=chunk_id,
                text=text,
                clean_text=clean_evidence_text(text),
                document_id=str(doc_id) if doc_id else None,
                source_name=source_name,
                page=page,
                pages=pages,
                score=float(score) if isinstance(score, int | float) else None,
            )
        )
    return normalized


def _extract_pages(meta: dict[str, Any]) -> list[int]:
    pages: list[int] = []
    raw_pages = meta.get("pages")
    if isinstance(raw_pages, list | tuple | set):
        for item in raw_pages:
            parsed = _coerce_page(item)
            if parsed is not None:
                pages.append(parsed)
    single = _coerce_page(meta.get("page"))
    if single is not None:
        pages.append(single)
    return sorted(set(pages))


def _coerce_page(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and value >= 1:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed >= 1 else None
    return None


def _split_line_sentences(line: str) -> list[str]:
    # Split Chinese sentences first while keeping trailing [1] citation tags attached.
    segments: list[str] = []
    start = 0
    for match in _CN_SENTENCE_SPLIT_RE.finditer(line):
        end = match.end()
        part = line[start:end].strip()
        if part:
            segments.append(part)
        start = end
    tail = line[start:].strip()
    if tail:
        segments.append(tail)

    final_parts: list[str] = []
    for seg in segments:
        en_parts = _TERMINAL_EN_SPLIT_RE.split(seg)
        for part in en_parts:
            stripped = part.strip()
            if stripped:
                final_parts.append(stripped)
    return final_parts


def _extract_candidate_sentences(clean_text: str) -> list[str]:
    candidates: list[str] = []
    for raw_line in clean_text.split("\n"):
        line = _LEADING_BULLET_RE.sub("", raw_line.strip()).strip()
        if len(line) < 12:
            continue
        for sentence in _split_line_sentences(line):
            cleaned = sentence.strip()
            if len(cleaned) < 12:
                continue
            if len(cleaned) > 190:
                cleaned = _trim_snippet(cleaned, max_chars=180)
            candidates.append(cleaned)
    return candidates


def _query_sentence_score(
    query: str,
    sentence: str,
    sentence_tokens: set[str],
    rank_index: int,
) -> float:
    q_tokens = set(tokenize_bilingual(query))
    if not q_tokens:
        return 1.0 / (1 + rank_index)
    overlap = len(q_tokens & sentence_tokens) / len(q_tokens)
    length_bonus = 1.0 if 24 <= len(sentence) <= 150 else 0.85
    rank_bonus = 1.0 / (1.0 + 0.12 * max(0, rank_index - 1))
    return overlap * length_bonus * rank_bonus


def _score_claim_against_evidence(
    claim_text: str,
    evidence_clean_text: str,
) -> tuple[float, str, list[str], float]:
    claim_norm = unicodedata.normalize("NFKC", claim_text)
    claim_tokens = set(tokenize_bilingual(claim_norm))
    if not claim_tokens or not evidence_clean_text:
        return 0.0, "", [], 0.0

    windows = _build_evidence_windows(evidence_clean_text)
    if not windows:
        windows = [_trim_snippet(evidence_clean_text, max_chars=180)]

    ev_norm_full = unicodedata.normalize("NFKC", evidence_clean_text).casefold()
    claim_anchors = _extract_factual_anchors(claim_norm)

    best_score = 0.0
    best_overlap = 0.0
    best_window = windows[0]
    best_missing_anchors: list[str] = []

    for window in windows:
        win_norm = unicodedata.normalize("NFKC", window)
        win_tokens = set(tokenize_bilingual(win_norm))
        overlap = len(claim_tokens & win_tokens) / len(claim_tokens)
        # Also reward direct substring match of long CJK/English spans for extractive precision.
        cjk_bonus = _cjk_char_overlap_bonus(claim_norm, win_norm)
        raw_score = min(1.0, 0.82 * overlap + 0.18 * cjk_bonus)

        win_lower = win_norm.casefold()
        missing = [
            anchor
            for anchor in claim_anchors
            if anchor.casefold() not in win_lower and anchor.casefold() not in ev_norm_full
        ]
        adjusted_score = raw_score
        if claim_anchors and missing:
            anchor_ratio = (len(claim_anchors) - len(missing)) / len(claim_anchors)
            adjusted_score = raw_score * (0.35 + 0.65 * anchor_ratio)
            if anchor_ratio == 0.0:
                adjusted_score = min(adjusted_score, 0.25)

        if adjusted_score > best_score or (adjusted_score == best_score and overlap > best_overlap):
            best_score = adjusted_score
            best_overlap = overlap
            best_window = window
            best_missing_anchors = missing

    # Soft boost when a claim synthesizes two non-adjacent lines within the same chunk.
    full_tokens = set(tokenize_bilingual(ev_norm_full))
    full_overlap = len(claim_tokens & full_tokens) / len(claim_tokens)
    if full_overlap > best_overlap + 0.12 and not best_missing_anchors:
        boosted = min(1.0, 0.65 * best_score + 0.35 * full_overlap)
        best_score = max(best_score, boosted)
        best_overlap = max(best_overlap, full_overlap)

    return best_score, _trim_snippet(best_window, max_chars=180), best_missing_anchors, best_overlap


def _build_evidence_windows(clean_text: str) -> list[str]:
    sentences = _extract_candidate_sentences(clean_text)
    if not sentences:
        return [clean_text[:180]] if clean_text else []
    windows: list[str] = list(sentences)
    for idx in range(len(sentences) - 1):
        pair = f"{sentences[idx]} {sentences[idx + 1]}"
        if len(pair) <= 260:
            windows.append(pair)
    return windows


def _extract_factual_anchors(text: str) -> list[str]:
    anchors: list[str] = []
    seen: set[str] = set()
    for match in _NUMERIC_ANCHOR_RE.finditer(text):
        token = match.group(0)
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            anchors.append(token)
    for match in _UPPER_ENTITY_RE.finditer(text):
        token = match.group(0)
        if token in {"PDF", "RAG", "LLM", "MCP", "API", "SSE", "CPU", "GPU", "SQL", "CSV", "JSON"}:
            continue
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            anchors.append(token)
    return anchors


def _cjk_char_overlap_bonus(a: str, b: str) -> float:
    a_chars = set(_CJK_CHAR_RE.findall(a))
    if not a_chars:
        return 0.0
    b_chars = set(_CJK_CHAR_RE.findall(b))
    return len(a_chars & b_chars) / len(a_chars)


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _trim_snippet(text: str, *, max_chars: int = 180) -> str:
    compact = _MULTI_SPACE_RE.sub(" ", text.replace("\n", " ")).strip()
    if len(compact) <= max_chars:
        return compact
    clipped = compact[:max_chars]
    for sep in ("。", "；", "，", ". ", "; ", ", ", " "):
        pos = clipped.rfind(sep)
        if pos >= max_chars // 2:
            return clipped[: pos + len(sep)].strip()
    return clipped.rstrip() + "…"


def _ensure_sentence_ending(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return stripped
    if stripped[-1] in "。！？.!?…":
        return stripped
    return f"{stripped}。"


def _format_page_hint(pages: list[int], fallback_page: int | None) -> str:
    if len(pages) > 1:
        return f"第 {pages[0]}–{pages[-1]} 页"
    if len(pages) == 1:
        return f"第 {pages[0]} 页"
    if fallback_page is not None:
        return f"第 {fallback_page} 页"
    return "命中片段"
