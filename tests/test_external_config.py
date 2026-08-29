# 功能：验证外部配置密钥拒绝和 env 白名单加载。
import os

from agent_mini.external_config import load_external_env_file


def test_external_env_loader_ignores_unknown_keys(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "EMBED_API_KEY=embed-secret\nUNRELATED_SECRET=must-not-load\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("EMBED_API_KEY", raising=False)
    monkeypatch.delenv("UNRELATED_SECRET", raising=False)

    report = load_external_env_file(env_file)

    assert report.loaded_keys == ("EMBED_API_KEY",)
    assert report.ignored_keys == ("UNRELATED_SECRET",)
    assert os.environ["EMBED_API_KEY"] == "embed-secret"
    assert "UNRELATED_SECRET" not in os.environ
