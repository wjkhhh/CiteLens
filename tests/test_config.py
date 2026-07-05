# 功能：验证配置加载、默认值和环境变量覆盖行为。
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class SettingsTests(unittest.TestCase):
    def test_package_exposes_version(self) -> None:
        import agent_mini

        self.assertIsInstance(agent_mini.__version__, str)
        self.assertTrue(agent_mini.__version__)

    def test_default_settings_use_project_paths(self) -> None:
        from agent_mini.config import Settings

        settings = Settings.load()

        self.assertEqual(settings.project_name, "agent-mini")
        self.assertEqual(settings.data_dir, Path("data"))
        self.assertEqual(settings.log_dir, Path("logs"))
        self.assertEqual(settings.retrieval_top_k, 5)
        self.assertTrue(settings.citation_required)

    def test_settings_file_and_environment_overrides(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = Path(tmpdir) / "settings.yaml"
            settings_path.write_text(
                "\n".join(
                    [
                        "project:",
                        "  name: demo-rag",
                        "retrieval:",
                        "  top_k: 9",
                        "no_answer:",
                        "  min_score: 0.42",
                        "  min_sources: 2",
                        "  citation_required: false",
                    ]
                ),
                encoding="utf-8",
            )

            old_env = {
                "AGENT_MINI_DATA_DIR": os.environ.get("AGENT_MINI_DATA_DIR"),
                "AGENT_MINI_LOG_DIR": os.environ.get("AGENT_MINI_LOG_DIR"),
            }
            os.environ["AGENT_MINI_DATA_DIR"] = "custom-data"
            os.environ["AGENT_MINI_LOG_DIR"] = "custom-logs"
            try:
                settings = Settings.load(settings_path)
            finally:
                for key, value in old_env.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

        self.assertEqual(settings.project_name, "demo-rag")
        self.assertEqual(settings.data_dir, Path("custom-data"))
        self.assertEqual(settings.log_dir, Path("custom-logs"))
        self.assertEqual(settings.retrieval_top_k, 9)
        self.assertEqual(settings.no_answer_min_score, 0.42)
        self.assertEqual(settings.no_answer_min_sources, 2)
        self.assertFalse(settings.citation_required)


if __name__ == "__main__":
    unittest.main()
