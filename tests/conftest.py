# 功能：隔离测试进程与宿主机真实服务配置，防止默认离线测试联网或泄露凭据。
from __future__ import annotations

import pytest

from agent_mini.external_config import ALLOWED_EXTERNAL_ENV_KEYS


@pytest.fixture(autouse=True)
def isolate_external_service_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test starts without inherited or third-party-loaded provider settings."""
    for key in ALLOWED_EXTERNAL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
