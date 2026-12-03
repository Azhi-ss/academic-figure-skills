from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "fig-draw" / "scripts"))

from init_render_audit import build_audit_skeleton  # noqa: E402
from validate_render_audit import validate_paths  # noqa: E402


def sample_spec(workspace: Path, image_path: Path) -> dict:
    return {
        "schema": "academic-figure/FigureSpec@1",
        "figure_id": "fig_init_test",
        "plan_revision": "plan-1",
        "sources": [
            {
                "kind": "user_instruction",
                "uri_or_path": "inline",
                "revision_or_page": "1",
                "evidence": "A -> B -> C",
            }
        ],
        "prompt": "Clean academic diagram showing A feeding B and C.",
        "aspect_ratio": "16:9",
        "final_width_mm": 183,
        "visible_text": ["A", "B", "C"],
        "layout": {
            "composition": "pipeline",
            "hero": "b",
            "reading_order": ["a", "b", "c"],
        },
        "topology": {
            "components": [
                {"id": "a", "label": "A"},
                {"id": "b", "label": "B"},
                {"id": "c", "label": "C"},
            ],
            "connections": [
                {
                    "from": "a",
                    "to": "b",
                    "kind": "executed",
                    "direction": "forward",
                    "line": "solid",
                    "label": "step1",
                },
                {
                    "id": "b_to_c",
                    "from": "b",
                    "to": "c",
                    "kind": "advisory",
                    "direction": "forward",
                },
            ],
        },
        "style_profile": "pastel-airy-ui",
        "style_preset": "现代柔彩空气风",
        "style_selection": "confirmed",
        "style_grammar": {"fills": "white canvas with pastel cards"},
        "semantic_color_roles": {"a": "#DBE7FB"},
        "reference_images": [],
        "must_not_claim": ["no empirical benchmark"],
        "forbidden_connections": ["c -> a"],
        "negative_constraints": ["no markdown"],
        "prompt_review": "waived",
        "workspace_root": str(workspace),
        "output_path": str(image_path),
    }


class InitRenderAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workspace = Path(tmp.name).resolve()
        self.image_path = self.workspace / "fig.png"
        self.image_path.write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")
        self.spec_path = self.workspace / "fig.spec.json"
        self.spec_path.write_text(
            json.dumps(sample_spec(self.workspace, self.image_path)),
            encoding="utf-8",
        )
        self.audit_path = self.workspace / "fig.audit.json"

    def test_skeleton_is_valid_unverified_record_with_fallback_ids(self) -> None:
        record = build_audit_skeleton(
            self.spec_path,
            self.image_path,
            revision="r0",
            edits_used=0,
            trusted_workspace_root=self.workspace,
        )
        self.audit_path.write_text(json.dumps(record), encoding="utf-8")

        report = validate_paths(self.spec_path, self.image_path, self.audit_path)
        self.assertEqual(1, report.exit_code, report.errors)
        self.assertEqual([], report.errors)
        self.assertEqual("edge_001", record["edges"][0]["id"])
        self.assertEqual("b_to_c", record["edges"][1]["id"])
        self.assertEqual("unspecified", record["edges"][1]["line"])
        self.assertEqual("", record["edges"][1]["label"])
        self.assertEqual(2, record["semantic_edits_remaining"])

    def test_completing_skeleton_transitions_to_exit_zero(self) -> None:
        record = build_audit_skeleton(
            self.spec_path,
            self.image_path,
            revision="r1",
            edits_used=1,
            trusted_workspace_root=self.workspace,
        )
        record["image_inspection"] = {"status": "pass", "evidence": "Inspected full image."}
        for node in record["nodes"]:
            node["status"] = "pass"
            node["evidence"] = f"Verified {node['id']} box and label."
        for edge in record["edges"]:
            edge["status"] = "pass"
            edge["evidence"] = f"Verified {edge['from']} -> {edge['to']}."
        for check in record["checks"].values():
            check["status"] = "pass"
            check["evidence"] = "All checks verified visually."
        record["pass"] = True
        self.audit_path.write_text(json.dumps(record), encoding="utf-8")

        report = validate_paths(self.spec_path, self.image_path, self.audit_path)
        self.assertEqual(0, report.exit_code, (report.errors, report.nonpassing))


if __name__ == "__main__":
    unittest.main()
