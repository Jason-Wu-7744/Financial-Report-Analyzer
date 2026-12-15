import json
import re
import unittest
from pathlib import Path


class SampleIndexTests(unittest.TestCase):
    def test_ready_reports_link_to_their_filing_in_the_index(self):
        samples = Path(__file__).resolve().parents[1] / "samples"
        manifest = json.loads((samples / "manifest.json").read_text(encoding="utf-8"))
        index = (samples / "README.md").read_text(encoding="utf-8")
        rows = [re.findall(r"\]\(([^)]+)\)", line) for line in index.splitlines()
                if line.startswith("|")]

        for report in manifest["samples"]:
            if report["status"] != "ready":
                continue
            with self.subTest(report=report["id"]):
                matches = [row for row in rows if report["path"] in row]
                self.assertEqual(len(matches), 1, report["path"])
                self.assertIn(report["source_url"], matches[0])
