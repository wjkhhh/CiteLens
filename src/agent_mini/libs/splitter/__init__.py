# 功能：导出文档切分组件抽象和默认递归切分器。
"""Document splitter contracts and defaults."""

from agent_mini.libs.splitter.base import BaseSplitter
from agent_mini.libs.splitter.recursive import RecursiveSplitter

__all__ = ["BaseSplitter", "RecursiveSplitter"]
