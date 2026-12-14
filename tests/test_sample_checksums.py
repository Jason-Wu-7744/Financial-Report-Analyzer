import hashlib
import json
import unittest
from pathlib import Path


class SampleChecksumTests(unittest.TestCase):
    def test_ready_reports_match_published_checksums(self):
        samples = Path(__file__).resolve().parents[1] / "samples"
        manifest = json.loads((samples / "manifest.json").read_text(encoding="utf-8"))
        for report in manifest["samples"]:
            if report["status"] == "ready":
                with self.subTest(report=report["id"]):
                    content = (samples / report["path"]).read_bytes()
                    digest = hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()
                    self.assertEqual(digest, report["provenance"]["artifact_sha256"])
