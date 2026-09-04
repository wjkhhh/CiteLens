# 功能：导出文档加载器抽象、PDF 加载器、parser adapter 和质量模型。
"""Document loader contracts and implementations."""

from agent_mini.ingestion.loaders.base import BaseLoader
from agent_mini.ingestion.loaders.pdf import PdfLoader, PdfLoaderError
from agent_mini.ingestion.loaders.pdf_parsers import (
    CallablePdfParser,
    HybridPdfParser,
    MarkItDownPdfParser,
    PdfParser,
    PdfParserConversionError,
    PdfParserDependencyError,
    PdfParserError,
    PdfParserOutput,
    PdfTextQualityPolicy,
    PdfTextQualityReport,
    PyMuPdfParser,
)

__all__ = [
    "BaseLoader",
    "CallablePdfParser",
    "HybridPdfParser",
    "MarkItDownPdfParser",
    "PdfLoader",
    "PdfLoaderError",
    "PdfParser",
    "PdfParserConversionError",
    "PdfParserDependencyError",
    "PdfParserError",
    "PdfParserOutput",
    "PdfTextQualityPolicy",
    "PdfTextQualityReport",
    "PyMuPdfParser",
]
