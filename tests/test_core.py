"""Pruebas unitarias mínimas para Papers Translator (sin necesitar GPU ni internet)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from papers_translator import config
from papers_translator.backends import (
    clean_llm_out,
    load_trans_cache,
    make_cache_key,
    polish_scientific_text,
    save_trans_cache,
    translation_looks_corrupt,
)
from papers_translator.cli import run_setup
from papers_translator.layout import (
    clean_pdf_block,
    split_reference_entries,
)


class TestPapersTranslatorCore(unittest.TestCase):
    def test_clean_pdf_block_hyphens_and_ligatures(self) -> None:
        raw = "hydro-\nlogical ﬁltering and $$\\ hbox {CO}_{2}$$   levels ."
        out = clean_pdf_block(raw)
        self.assertIn("hydrological", out)
        self.assertIn("filtering", out)
        self.assertIn("CO₂", out)
        self.assertNotIn("$$", out)

    def test_split_references_parentheses(self) -> None:
        blocks = [
            "(1) Smith, A. Title one. J. Sci. 2020, 1, 1–5. (2) Jones, B. Title two. Chem. Rev. 2021, 2, 10–20. (3) Lee, C. Title three. Nature 2022, 3, 30–40."
        ]
        entries = split_reference_entries(blocks)
        self.assertEqual(len(entries), 3)
        self.assertTrue(entries[0].startswith("(1)"))
        self.assertTrue(entries[2].startswith("(3)"))

    def test_split_references_brackets(self) -> None:
        blocks = [
            "[1] Alpha, A. Water. 2020. [2] Beta, B. Soil. 2021. [3] Gamma, C. Air. 2022."
        ]
        entries = split_reference_entries(blocks)
        self.assertEqual(len(entries), 3)
        self.assertTrue(entries[1].startswith("[2]"))

    def test_split_references_dotted_nature_mdpi(self) -> None:
        blocks = [
            "1. Ajjur, S. B. & Al-Ghamdi, S. G. Exploring urban growth. Sci. Rep. 12, 12265 (2022). "
            "2. Salmoral, G. Drivers influencing streamflow. Sci. Total Environ. 503, 258 (2015). "
            "3. Xia, C. Quantitative hydrological response. J. Hydrol. 44, 101222 (2022)."
        ]
        entries = split_reference_entries(blocks)
        self.assertEqual(len(entries), 3)
        self.assertTrue(entries[0].startswith("1."))
        self.assertTrue(entries[2].startswith("3."))

    def test_clean_and_corrupt_guards(self) -> None:
        self.assertEqual(clean_llm_out('Here is the translation: "Hola mundo"'), "Hola mundo")
        self.assertEqual(polish_scientific_text("1 Beyond los límites (DSC) (DSC)", "es", "Beyond limits"), "Más allá de los límites (DSC)")
        self.assertTrue(translation_looks_corrupt("Short text here with enough characters to test ratio.", "<<<1>>> broken"))
        self.assertFalse(translation_looks_corrupt("The model achieved high accuracy on test data.", "El modelo alcanzó una alta precisión en los datos de prueba."))

    def test_sha256_cache_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cache.json"
            k = make_cache_key("hello", "en", "es", "ollama:qwen2.5:3b")
            save_trans_cache({k: "hola"}, cache_path=p)
            loaded = load_trans_cache(cache_path=p)
            self.assertEqual(loaded.get(k), "hola")

    def test_cli_help(self) -> None:
        res = subprocess.run(
            [sys.executable, "-m", "papers_translator", "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0)
        self.assertIn("--doctor", res.stdout)
        self.assertIn("--setup", res.stdout)

    def test_cache_dir_dotenv_loading_and_save(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "pt_cache"
            env_overrides = {
                "PAPERS_TRANSLATOR_CACHE_DIR": str(cache_dir),
            }
            with mock.patch.dict(os.environ, env_overrides, clear=False):
                os.environ.pop("GEMINI_API_KEY", None)
                os.environ.pop("GEMINI_MODEL", None)
                env_file = config.get_cache_dir() / ".env"
                env_file.write_text(
                    "# config de prueba\nGEMINI_API_KEY=test-placeholder-value\nGEMINI_MODEL=example-flash-model\n",
                    encoding="utf-8",
                )
                config.load_dotenv_simple()
                self.assertEqual(config.get_gemini_config(), ("test-placeholder-value", "example-flash-model"))

                # save_user_env_vars actualiza sin perder comentarios ni líneas existentes
                os.environ.pop("GEMINI_MODEL", None)
                config.save_user_env_vars({"GEMINI_MODEL": "updated-model"})
                text = env_file.read_text(encoding="utf-8")
                self.assertIn("# config de prueba", text)
                self.assertIn("GEMINI_MODEL=updated-model", text)
                self.assertEqual(config.get_gemini_config()[1], "updated-model")

                os.environ.pop("GEMINI_API_KEY", None)
                os.environ.pop("GEMINI_MODEL", None)

    def test_setup_done_marker_and_non_interactive_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "pt_cache"
            with mock.patch.dict(os.environ, {"PAPERS_TRANSLATOR_CACHE_DIR": str(cache_dir)}, clear=False):
                self.assertFalse(config.is_setup_done())
                marker = config.mark_setup_done({"version": "1.0.0", "fake_api_key": "must-not-appear"})
                self.assertTrue(config.is_setup_done())
                content = marker.read_text(encoding="utf-8")
                self.assertNotIn("must-not-appear", content)

                with mock.patch.object(sys.stdin, "isatty", return_value=False):
                    self.assertEqual(run_setup(), 0)


if __name__ == "__main__":
    unittest.main()
