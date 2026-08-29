# 功能：导出视觉 Caption provider 抽象接口和 OpenAI-compatible 实现。
"""Vision caption provider contracts."""

from agent_mini.libs.vision.base import BaseVisionCaptioner
from agent_mini.libs.vision.openai_compatible import OpenAICompatibleVisionCaptioner

__all__ = ["BaseVisionCaptioner", "OpenAICompatibleVisionCaptioner"]
