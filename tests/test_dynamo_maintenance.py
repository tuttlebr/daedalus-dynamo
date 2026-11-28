import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/daedalus-dynamo-maintainer/scripts"))
import review_inputs  # noqa: E402


class MaintenanceInputTests(unittest.TestCase):
    def test_evidence_selection_is_bounded_and_omits_log_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            earlier = root / "worker.log"
            earlier.write_text("FailedMount\n")
            os.utime(earlier, (1, 1))
            latest = root / "retry.log"
            latest.write_bytes(b"EMFILE\n" + b" " * review_inputs.TAIL_BYTES + b"OOMKilled private-payload")
            (root / "rendered.yaml").write_text("private-manifest")
            (root / "link.log").symlink_to(earlier)
            result = review_inputs.recent_evidence([root, latest], limit=1)

        self.assertEqual(result["matching_files"], 2)
        self.assertEqual(len(result["recent"]), 1)
        self.assertTrue(result["recent"][0]["path"].endswith("/retry.log"))
        self.assertEqual(result["recent"][0]["tail_markers"], ["gpu memory"])
        self.assertNotIn("private-payload", json.dumps(result))

    def test_drift_requires_matching_provenance_and_reports_the_fields(self):
        pinned = b"title: original\noptions: {tp: 1}\n"
        current = b"title: revised\noptions: {tp: 1}\n"
        profile = {
            "values": "values/spark.yaml",
            "source": {
                "repository": "https://github.com/NVIDIA/local-ai-inference-recipes",
                "commit": "a" * 40,
                "path": "models/example/recipe.yaml",
                "sha256": hashlib.sha256(pinned).hexdigest(),
            },
        }
        head = "b" * 40
        with patch.object(review_inputs, "fetch", side_effect=[current, pinned]) as fetch:
            result = review_inputs.compare_spark(profile, head)
        self.assertEqual(result["status"], "content changed")
        self.assertEqual(result["changed_fields"], ["title"])
        self.assertIn(head, fetch.call_args_list[0].args[0])
        self.assertIn(profile["source"]["commit"], fetch.call_args_list[1].args[0])

        with patch.object(review_inputs, "fetch", return_value=pinned):
            self.assertEqual(review_inputs.compare_spark(profile, head)["status"], "matches lock")
        with patch.object(review_inputs, "fetch", side_effect=[current, b"wrong baseline"]):
            self.assertEqual(review_inputs.compare_spark(profile, head)["status"], "unavailable")
        missing = HTTPError("https://example.com", 404, "not found", {}, None)
        with patch.object(review_inputs, "fetch", side_effect=missing):
            self.assertEqual(review_inputs.compare_spark(profile, head)["status"], "path missing")

    def test_unreachable_sources_leave_freshness_unknown(self):
        with patch.object(review_inputs, "fetch", side_effect=URLError("network down")):
            self.assertEqual(review_inputs.latest_dynamo()["status"], "unavailable")
            sources = review_inputs.spark_sources(ROOT / "config/model-catalog/nvidia-spark.json")
            self.assertEqual(sources["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
