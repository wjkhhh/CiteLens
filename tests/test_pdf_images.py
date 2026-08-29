# 功能：验证 PDF 内嵌图片仅在内存中提取，并生成稳定的页码与引用。
from __future__ import annotations

from pathlib import Path

import pymupdf

from agent_mini.ingestion.pdf_images import PyMuPdfImageExtractor


def _write_pdf_with_repeated_in_memory_image(path: Path) -> None:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 80, 72), False)
    pixmap.clear_with(120)
    image_bytes = pixmap.tobytes("png")

    document = pymupdf.open()
    try:
        for _ in range(2):
            page = document.new_page(width=120, height=100)
            page.insert_image(pymupdf.Rect(10, 10, 90, 82), stream=image_bytes)
        document.save(path)
    finally:
        document.close()


def test_pdf_image_extractor_uses_stable_refs_without_persisting_images(tmp_path: Path) -> None:
    pdf_path = tmp_path / "diagram.pdf"
    _write_pdf_with_repeated_in_memory_image(pdf_path)

    images = PyMuPdfImageExtractor().extract(pdf_path)

    assert [(image.page, image.image_index) for image in images] == [(1, 1), (2, 1)]
    assert [image.source_ref for image in images] == [
        "pdf://page/1/image/1",
        "pdf://page/2/image/1",
    ]
    assert all(image.width == 80 and image.height == 72 for image in images)
    assert all(image.mime_type == "image/png" for image in images)
    assert images[0].content == images[1].content
    assert images[0].sha256 == images[1].sha256
    assert list(tmp_path.iterdir()) == [pdf_path]
