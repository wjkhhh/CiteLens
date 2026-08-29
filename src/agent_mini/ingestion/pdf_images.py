# 功能：从 PDF 中以内存字节形式提取内嵌图片并生成稳定引用。
"""In-memory PDF image extraction contracts and PyMuPDF implementation."""

from __future__ import annotations

import hashlib
import importlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ExtractedPdfImage:
    """One embedded PDF image kept entirely in memory."""

    page: int
    image_index: int
    width: int
    height: int
    mime_type: str
    content: bytes
    sha256: str
    source_ref: str


class PyMuPdfImageExtractor:
    """Extract embedded images with PyMuPDF without persisting image bytes."""

    def extract(self, path: Path) -> tuple[ExtractedPdfImage, ...]:
        pymupdf: Any = importlib.import_module("pymupdf")
        document = pymupdf.open(path)
        extracted: list[ExtractedPdfImage] = []
        try:
            for page_offset in range(document.page_count):
                page_number = page_offset + 1
                page = document.load_page(page_offset)
                for image_index, image_info in enumerate(page.get_images(full=True), start=1):
                    xref = image_info[0]
                    image = document.extract_image(xref)
                    content = bytes(image["image"])
                    extracted.append(
                        ExtractedPdfImage(
                            page=page_number,
                            image_index=image_index,
                            width=int(image_info[2]),
                            height=int(image_info[3]),
                            mime_type=_mime_type(str(image.get("ext", ""))),
                            content=content,
                            sha256=hashlib.sha256(content).hexdigest(),
                            source_ref=(f"pdf://page/{page_number}/image/{image_index}"),
                        )
                    )
        finally:
            document.close()
        return tuple(sorted(extracted, key=lambda item: (item.page, item.image_index)))


def _mime_type(extension: str) -> str:
    normalized = extension.strip().lower()
    if normalized in {"jpg", "jpeg"}:
        return "image/jpeg"
    if normalized == "png":
        return "image/png"
    return f"image/{normalized}" if normalized else "application/octet-stream"
