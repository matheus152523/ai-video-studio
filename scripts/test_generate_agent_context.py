import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import generate_agent_context as generator


class ContextTests(unittest.TestCase):
    def test_snapshot_and_exclusions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "repo"
            repo.mkdir()
            def git(*args):
                return subprocess.check_output(["git", "-C", str(repo), *args])
            git("init")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Test")
            for name, content in {
                "AGENTS.md": "rules",
                "services/api/app/rank.py": "rank = 1",
                "services/api/app/.env": "private",
                "services/api/app/key.py": "-----BEGIN PRIVATE KEY-----",
                "services/api/app/video.mp4": "media",
                "apps/desktop/src/App.tsx": "frontend",
            }.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            git("add", ".")
            git("commit", "-m", "fixture")
            (repo / "services/api/app/rank.py").write_text("uncommitted")
            output = root / "packs"
            with patch.object(generator, "git", git):
                manifest = generator.generate(output)
            content = (output / "GEMINI_1_CONTEXT.md").read_text(encoding="utf-8")
            self.assertIn("rank = 1", content)
            for excluded in ("uncommitted", "PRIVATE KEY", "video.mp4", ".env", "frontend"):
                self.assertNotIn(excluded, content)
            self.assertEqual(manifest["commit"], git("rev-parse", "HEAD").decode().strip())
            self.assertEqual(len(manifest["packs"]), 5)
            self.assertEqual(json.loads((output / "manifest.json").read_text()), manifest)

    def test_path_filter(self):
        self.assertFalse(generator.allowed("services/api/app/credentials.json"))
        self.assertFalse(generator.allowed("services/api/app/models/model.json"))
        self.assertTrue(generator.allowed("services/api/app/main.py"))


if __name__ == "__main__":
    unittest.main()
