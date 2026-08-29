# 功能：定义视觉图片说明组件的抽象接口。
"""Vision captioning abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod


class BaseVisionCaptioner(ABC):
    """Generates a text caption for one in-memory image."""

    @abstractmethod
    def caption_image(self, content: bytes, mime_type: str) -> str:
        """Return a non-empty caption for one image."""
