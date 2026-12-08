import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from artifact_manifest import ManifestError, create_manifest, verify_manifest  # noqa: E402


class ArtifactManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "candidate.msi").write_bytes(b"synthetic installer")
        self.provenance = {
            "repository": "owner/repo",
            "commit": "a" * 40,
            "ref": "refs/heads/main",
            "workflow": "Quality",
            "run_id": "123",
            "run_attempt": "1",
        }

    def tearDown(self):
        self.temp.cleanup()

    def create(self):
        return create_manifest(self.root, "artifact-manifest.json", ["candidate.msi"], self.provenance)

    def test_round_trip_records_digest_and_provenance(self):
        manifest = self.create()
        self.assertEqual(manifest, verify_manifest(self.root, "artifact-manifest.json"))
        self.assertEqual(manifest["files"][0]["size_bytes"], len(b"synthetic installer"))
        self.assertEqual(manifest["provenance"]["commit"], "a" * 40)

    def test_verifier_rejects_modified_file(self):
        self.create()
        (self.root / "candidate.msi").write_bytes(b"changed")
        with self.assertRaises(ManifestError):
            verify_manifest(self.root, "artifact-manifest.json")

    def test_verifier_rejects_missing_file(self):
        self.create()
        (self.root / "candidate.msi").unlink()
        with self.assertRaises((ManifestError, FileNotFoundError)):
            verify_manifest(self.root, "artifact-manifest.json")

    def test_verifier_rejects_unlisted_file(self):
        self.create()
        (self.root / "extra.bin").write_bytes(b"unlisted")
        with self.assertRaises(ManifestError):
            verify_manifest(self.root, "artifact-manifest.json")

    def test_create_rejects_path_traversal(self):
        with self.assertRaises(ManifestError):
            create_manifest(self.root, "artifact-manifest.json", ["../outside"], self.provenance)

    def test_verifier_rejects_path_traversal_in_manifest(self):
        self.create()
        path = self.root / "artifact-manifest.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["files"][0]["path"] = "../outside"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ManifestError):
            verify_manifest(self.root, "artifact-manifest.json")


    def test_create_rejects_noncanonical_path_spellings(self):
        for relative in ("nested//candidate.msi", "nested/./candidate.msi"):
            with self.subTest(relative=relative), self.assertRaises(ManifestError):
                create_manifest(self.root, "artifact-manifest.json", [relative], self.provenance)

    def test_create_rejects_equivalent_path_aliases(self):
        with self.assertRaises(ManifestError):
            create_manifest(self.root, "artifact-manifest.json", ["candidate.msi", "./candidate.msi"], self.provenance)

    def test_create_rejects_noncanonical_manifest_output(self):
        with self.assertRaises(ManifestError):
            create_manifest(self.root, "./artifact-manifest.json", ["candidate.msi"], self.provenance)

    def test_verifier_rejects_noncanonical_path_spelling(self):
        self.create()
        path = self.root / "artifact-manifest.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["files"][0]["path"] = "./candidate.msi"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ManifestError):
            verify_manifest(self.root, "artifact-manifest.json")

if __name__ == "__main__":
    unittest.main()
