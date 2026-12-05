"""Model-free checks: song normalization, ComfyUI workflow graphs and config overrides.

Run with:  python -m unittest discover -s tests
"""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import song  # noqa: E402


class SongTests(unittest.TestCase):
    def test_default_song_normalizes(self):
        normalized = song.normalize_song(dict(song.DEFAULT_SONG), new_seed=True)
        self.assertEqual(normalized["engine"], "yue2")
        self.assertIsInstance(normalized["seed"], int)

    def test_rejects_unknown_engine(self):
        with self.assertRaises(ValueError):
            song.normalize_song({**song.DEFAULT_SONG, "engine": "nope"})

    def test_keyscale_mapping(self):
        self.assertEqual(song.ace_keyscale("F#m"), "F# minor")
        self.assertEqual(song.ace_keyscale("Bb Major"), "Bb major")
        self.assertEqual(song.ace_keyscale("???"), "C major")

    def test_yue2_workflow(self):
        data = song.normalize_song(dict(song.DEFAULT_SONG), new_seed=True)
        graph = song.build_workflow(data, "a" * 32)
        classes = {node["class_type"] for node in graph.values()}
        self.assertIn("YuE2GenerateMusic", classes)
        self.assertIn("YuE2GenerateABC", classes)
        self.assertEqual(graph["8"]["class_type"], "SaveAudio")

    def test_ace_workflows(self):
        for engine in ("ace15_turbo", "ace15_sft"):
            data = song.normalize_song({**song.DEFAULT_SONG, "engine": engine, "language": "Instrumental"},
                                       new_seed=True)
            graph = song.build_workflow(data, "b" * 32)
            self.assertEqual(graph["1"]["inputs"]["unet_name"], song.ENGINES[engine]["unet"])
            self.assertEqual(graph["3"]["inputs"]["lyrics"], "[Instrumental]")
            self.assertEqual(graph["6"]["inputs"]["steps"], song.ENGINES[engine]["steps"])

    def test_engine_licenses_declared(self):
        for item in song.ENGINES.values():
            self.assertTrue(item["model_license"])
            self.assertTrue(item["model_terms"].startswith("https://"))


class ConfigTests(unittest.TestCase):
    def test_env_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            old = dict(os.environ)
            try:
                os.environ.update(RELAY_DATA_DIR=folder, RELAY_STUDIO_PORT="8799",
                                  RELAY_CONFIG=str(Path(folder) / "missing.json"))
                import config
                config = importlib.reload(config)
                self.assertEqual(config.DATA, Path(folder))
                self.assertEqual(config.PORT, 8799)
            finally:
                os.environ.clear()
                os.environ.update(old)
                importlib.reload(sys.modules["config"])


if __name__ == "__main__":
    unittest.main()
