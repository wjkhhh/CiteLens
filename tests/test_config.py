# 功能：验证配置加载、默认值、环境变量覆盖、真实服务 provider 映射和 LLM 合成开关行为。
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
        self.assertEqual(settings.retrieval_candidate_multiplier, 3)
        self.assertEqual(settings.retrieval_dense_weight, 0.7)
        self.assertEqual(settings.retrieval_sparse_weight, 0.3)
        self.assertEqual(settings.retrieval_query_expansion_profile, "none")
        self.assertEqual(settings.retrieval_query_expansion_collections, ())
        self.assertEqual(settings.retrieval_candidate_selection_profile, "none")
        self.assertEqual(settings.retrieval_candidate_selection_collections, ())
        self.assertEqual(settings.pdf_parser, "markitdown")
        self.assertEqual(settings.ingestion_chunk_size, 1000)
        self.assertEqual(settings.ingestion_chunk_overlap, 100)
        self.assertEqual(settings.reranker_provider, "none")
        self.assertEqual(settings.reranker_top_m, 8)
        self.assertEqual(settings.reranker_fusion_rank_weight, 0.0)
        self.assertEqual(settings.reranker_timeout_seconds, 20)
        self.assertEqual(settings.reranker_failure_threshold, 2)
        self.assertEqual(
            settings.reranker_model,
            "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        )
        self.assertTrue(settings.citation_required)
        self.assertIsNone(settings.no_answer_min_rerank_score)
        self.assertEqual(settings.embedding_max_retries, 2)
        self.assertEqual(settings.embedding_retry_backoff_seconds, 1.0)
        self.assertFalse(settings.llm_answer_enabled)

    def test_pdf_parser_loads_from_yaml_and_environment_override(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text("pdf:\n  parser: markitdown\n", encoding="utf-8")
            self.assertEqual(Settings.load(path).pdf_parser, "markitdown")
            old_env = _set_env({"AGENT_MINI_PDF_PARSER": "pymupdf"})
            try:
                settings = Settings.load(path)
            finally:
                _restore_env(old_env)

        self.assertEqual(settings.pdf_parser, "pymupdf")

    def test_settings_file_and_environment_overrides(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            settings_path = Path(tmpdir) / "settings.yaml"
            settings_path.write_text(
                "\n".join(
                    [
                        "project:",
                        "  name: demo-rag",
                        "ingestion:",
                        "  chunk_size: 420",
                        "  chunk_overlap: 64",
                        "retrieval:",
                        "  top_k: 9",
                        "  candidate_multiplier: 4",
                        "  rrf_rank_constant: 30",
                        "  dense_weight: 0.8",
                        "  sparse_weight: 0.2",
                        "  query_expansion_profile: finance",
                        "  query_expansion_collections:",
                        "    - public-financebench",
                        "  candidate_selection_profile: finance_period",
                        "  candidate_selection_collections: public-financebench, finance-archive",
                        "providers:",
                        "  reranker: llm",
                        "reranker:",
                        "  top_m: 6",
                        "  fusion_rank_weight: 0.6",
                        "  timeout_seconds: 11",
                        "  failure_threshold: 3",
                        "  cooldown_seconds: 120",
                        "  model: local-model",
                        "  max_length: 256",
                        "no_answer:",
                        "  min_score: 0.42",
                        "  min_rerank_score: -3.0",
                        "  min_sources: 2",
                        "  citation_required: false",
                        "llm:",
                        "  answer_enabled: true",
                    ]
                ),
                encoding="utf-8",
            )

            old_env = _set_env(
                {
                    "AGENT_MINI_DATA_DIR": "custom-data",
                    "AGENT_MINI_LOG_DIR": "custom-logs",
                    "AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT": "0.4",
                }
            )
            try:
                settings = Settings.load(settings_path)
            finally:
                _restore_env(old_env)

        self.assertEqual(settings.project_name, "demo-rag")
        self.assertEqual(settings.ingestion_chunk_size, 420)
        self.assertEqual(settings.ingestion_chunk_overlap, 64)
        self.assertEqual(settings.data_dir, Path("custom-data"))
        self.assertEqual(settings.log_dir, Path("custom-logs"))
        self.assertEqual(settings.retrieval_top_k, 9)
        self.assertEqual(settings.retrieval_candidate_multiplier, 4)
        self.assertEqual(settings.retrieval_rrf_rank_constant, 30)
        self.assertEqual(settings.retrieval_dense_weight, 0.8)
        self.assertEqual(settings.retrieval_sparse_weight, 0.2)
        self.assertEqual(settings.retrieval_query_expansion_profile, "finance")
        self.assertEqual(
            settings.retrieval_query_expansion_collections,
            ("public-financebench",),
        )
        self.assertEqual(settings.retrieval_candidate_selection_profile, "finance_period")
        self.assertEqual(
            settings.retrieval_candidate_selection_collections,
            ("public-financebench", "finance-archive"),
        )
        self.assertEqual(settings.reranker_provider, "llm")
        self.assertEqual(settings.reranker_top_m, 6)
        self.assertEqual(settings.reranker_fusion_rank_weight, 0.4)
        self.assertEqual(settings.reranker_timeout_seconds, 11)
        self.assertEqual(settings.reranker_failure_threshold, 3)
        self.assertEqual(settings.reranker_cooldown_seconds, 120)
        self.assertEqual(settings.reranker_model, "local-model")
        self.assertEqual(settings.reranker_max_length, 256)
        self.assertEqual(settings.no_answer_min_score, 0.42)
        self.assertEqual(settings.no_answer_min_rerank_score, -3.0)
        self.assertEqual(settings.no_answer_min_sources, 2)
        self.assertFalse(settings.citation_required)
        self.assertTrue(settings.llm_answer_enabled)

    def test_reranker_fusion_rank_weight_rejects_out_of_range_yaml(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text("reranker:\n  fusion_rank_weight: 1.1\n", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "reranker.fusion_rank_weight"):
                Settings.load(path)

    def test_query_expansion_profile_rejects_unsupported_value(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text(
                "retrieval:\n  query_expansion_profile: unknown\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "retrieval.query_expansion_profile"):
                Settings.load(path)

    def test_candidate_selection_profile_rejects_unsupported_value(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text(
                "retrieval:\n  candidate_selection_profile: unknown\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "retrieval.candidate_selection_profile"):
                Settings.load(path)

    def test_query_expansion_collections_accept_comma_separated_fallback_format(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text(
                "retrieval:\n"
                "  query_expansion_profile: finance\n"
                "  query_expansion_collections: public-financebench, finance-archive\n",
                encoding="utf-8",
            )

            settings = Settings.load(path)

        self.assertEqual(
            settings.retrieval_query_expansion_collections,
            ("public-financebench", "finance-archive"),
        )

    def test_reranker_fusion_rank_weight_rejects_non_finite_environment(self) -> None:
        from agent_mini.config import Settings

        old_env = _set_env({"AGENT_MINI_RERANKER_FUSION_RANK_WEIGHT": "nan"})
        try:
            with self.assertRaisesRegex(ValueError, "reranker.fusion_rank_weight"):
                Settings.load(path="missing-settings.yaml")
        finally:
            _restore_env(old_env)

    def test_environment_can_enable_llm_answer_synthesis(self) -> None:
        from agent_mini.config import Settings

        old_env = _set_env({"AGENT_MINI_ENABLE_LLM_ANSWER": "true"})
        try:
            settings = Settings.load(path="missing-settings.yaml")
        finally:
            _restore_env(old_env)

        self.assertTrue(settings.llm_answer_enabled)

    def test_default_settings_keep_vision_disabled(self) -> None:
        from agent_mini.config import Settings

        settings = Settings.load(path="missing-settings.yaml")

        self.assertFalse(settings.vision_enabled)
        self.assertEqual(settings.vision_provider, "none")
        self.assertEqual(settings.vision_base_url, "")
        self.assertEqual(settings.vision_model_id, "")
        self.assertEqual(settings.vision_api_key, "")
        self.assertEqual(settings.vision_timeout, 60)
        self.assertEqual(settings.vision_max_images_per_pdf, 20)
        self.assertEqual(settings.vision_min_width, 64)
        self.assertEqual(settings.vision_min_height, 64)
        self.assertEqual(settings.vision_max_image_bytes, 4194304)

    def test_volcengine_vision_settings_load_from_yaml_and_env(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text(
                "providers:\n  vision: volcengine\n"
                "vision:\n  enabled: true\n"
                "  base_url: https://ark.cn-beijing.volces.com/api/v3\n"
                "  model: vision-endpoint\n"
                "  timeout: 60\n"
                "  max_images_per_pdf: 20\n"
                "  min_width: 64\n"
                "  min_height: 64\n"
                "  max_image_bytes: 4194304\n",
                encoding="utf-8",
            )
            old_env = _set_env({"VISION_API_KEY": "vision-secret"})
            try:
                settings = Settings.load(path)
            finally:
                _restore_env(old_env)

        self.assertTrue(settings.vision_enabled)
        self.assertEqual(settings.vision_provider, "volcengine")
        self.assertEqual(settings.vision_base_url, "https://ark.cn-beijing.volces.com/api/v3")
        self.assertEqual(settings.vision_model_id, "vision-endpoint")
        self.assertEqual(settings.vision_api_key, "vision-secret")
        self.assertEqual(settings.vision_timeout, 60)
        self.assertEqual(settings.vision_max_images_per_pdf, 20)
        self.assertEqual(settings.vision_min_width, 64)
        self.assertEqual(settings.vision_min_height, 64)
        self.assertEqual(settings.vision_max_image_bytes, 4194304)

    def test_vision_settings_environment_overrides_yaml(self) -> None:
        from agent_mini.config import Settings

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "settings.yaml"
            path.write_text(
                "providers:\n  vision: none\n"
                "vision:\n  enabled: false\n"
                "  base_url: https://yaml.example/v1\n"
                "  model: yaml-model\n"
                "  timeout: 10\n"
                "  max_images_per_pdf: 5\n"
                "  min_width: 32\n"
                "  min_height: 32\n"
                "  max_image_bytes: 1024\n",
                encoding="utf-8",
            )
            old_env = _set_env(
                {
                    "AGENT_MINI_ENABLE_VISION": "true",
                    "AGENT_MINI_VISION_PROVIDER": "openai_compatible",
                    "VISION_BASE_URL": "https://env.example/v1",
                    "VISION_MODEL_ID": "env-model",
                    "VISION_API_KEY": "env-secret",
                    "VISION_TIMEOUT": "45",
                    "VISION_MAX_IMAGES_PER_PDF": "12",
                    "VISION_MIN_WIDTH": "80",
                    "VISION_MIN_HEIGHT": "96",
                    "VISION_MAX_IMAGE_BYTES": "2097152",
                }
            )
            try:
                settings = Settings.load(path)
            finally:
                _restore_env(old_env)

        self.assertTrue(settings.vision_enabled)
        self.assertEqual(settings.vision_provider, "openai_compatible")
        self.assertEqual(settings.vision_base_url, "https://env.example/v1")
        self.assertEqual(settings.vision_model_id, "env-model")
        self.assertEqual(settings.vision_api_key, "env-secret")
        self.assertEqual(settings.vision_timeout, 45)
        self.assertEqual(settings.vision_max_images_per_pdf, 12)
        self.assertEqual(settings.vision_min_width, 80)
        self.assertEqual(settings.vision_min_height, 96)
        self.assertEqual(settings.vision_max_image_bytes, 2097152)

    def test_vision_limits_must_be_positive(self) -> None:
        from agent_mini.config import Settings

        for field in (
            "timeout",
            "max_images_per_pdf",
            "min_width",
            "min_height",
            "max_image_bytes",
        ):
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as tmpdir:
                    path = Path(tmpdir) / "settings.yaml"
                    path.write_text(
                        f"vision:\n  enabled: true\n  {field}: 0\n",
                        encoding="utf-8",
                    )

                    with self.assertRaisesRegex(ValueError, f"vision\\.{field}"):
                        Settings.load(path)

    def test_external_env_aliases_map_to_real_service_settings(self) -> None:
        from agent_mini.config import Settings

        old_env = _set_env(
            {
                "EMBED_MODEL_TYPE": "dashscope",
                "EMBED_MODEL_NAME": "text-embedding-v3",
                "EMBED_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "EMBED_API_KEY": "embed-secret",
                "EMBED_BATCH_SIZE": "7",
                "EMBED_MAX_RETRIES": "4",
                "EMBED_RETRY_BACKOFF_SECONDS": "0.25",
                "QDRANT_URL": "http://localhost:6333",
                "QDRANT_COLLECTION": "external_vectors",
                "QDRANT_VECTOR_SIZE": "1024",
                "QDRANT_DISTANCE": "cosine",
                "LLM_API_KEY": "llm-secret",
                "LLM_BASE_URL": "https://api.deepseek.com/v1",
                "LLM_MODEL_ID": "deepseek-v4-pro",
            }
        )
        try:
            settings = Settings.load(path="missing-settings.yaml")
        finally:
            _restore_env(old_env)

        self.assertEqual(settings.embedding_provider, "dashscope")
        self.assertEqual(settings.embedding_model, "text-embedding-v3")
        self.assertEqual(settings.embedding_dimension, 1024)
        self.assertEqual(settings.embedding_batch_size, 7)
        self.assertEqual(settings.embedding_max_retries, 4)
        self.assertEqual(settings.embedding_retry_backoff_seconds, 0.25)
        self.assertEqual(settings.vector_store_provider, "qdrant")
        self.assertEqual(settings.qdrant_collection, "external_vectors")
        self.assertEqual(settings.llm_provider, "deepseek")
        self.assertEqual(settings.llm_model_id, "deepseek-v4-pro")
        self.assertFalse(settings.llm_answer_enabled)

    def test_embedding_retry_settings_reject_negative_values(self) -> None:
        from agent_mini.config import Settings

        for field, value in (("max_retries", -1), ("retry_backoff_seconds", -0.1)):
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as tmpdir:
                    path = Path(tmpdir) / "settings.yaml"
                    path.write_text(
                        f"embedding:\n  {field}: {value}\n",
                        encoding="utf-8",
                    )

                    with self.assertRaisesRegex(ValueError, f"embedding\\.{field}"):
                        Settings.load(path)

    def test_settings_reject_plaintext_api_keys_even_when_empty(self) -> None:
        from agent_mini.config import Settings

        for section in ("embedding", "vision", "llm", "qdrant"):
            for api_key in ("leaked", ""):
                with self.subTest(section=section, api_key=api_key):
                    with tempfile.TemporaryDirectory() as tmpdir:
                        path = Path(tmpdir) / "settings.yaml"
                        path.write_text(f"{section}:\n  api_key: {api_key}\n", encoding="utf-8")

                        with self.assertRaisesRegex(ValueError, f"{section}\\.api_key"):
                            Settings.load(path)


def test_real_service_settings_use_calibrated_dense_threshold() -> None:
    from agent_mini.config import Settings

    local_settings = Settings.load(ROOT / "config" / "settings.yaml")
    real_service_path = ROOT / "config" / "settings.real-services.example.yaml"
    real_service_settings = Settings.load(real_service_path)
    real_service_example = real_service_path.read_text(encoding="utf-8")

    assert local_settings.no_answer_min_score == 0.2
    assert real_service_settings.no_answer_min_score == 0.53
    assert "DashScope embedding" in real_service_example
    assert "chunking" in real_service_example
    assert "真实 PDF 基线语料" in real_service_example


def _set_env(values: dict[str, str]) -> dict[str, str | None]:
    old_env = {key: os.environ.get(key) for key in values}
    for key, value in values.items():
        os.environ[key] = value
    return old_env


def _restore_env(values: dict[str, str | None]) -> None:
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


if __name__ == "__main__":
    unittest.main()
