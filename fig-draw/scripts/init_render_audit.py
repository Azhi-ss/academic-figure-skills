#!/usr/bin/env python3
"""Initialize a RenderAudit@2 skeleton bound to an exact FigureSpec and image.

Optionally strips image provenance metadata first (--clean-metadata) so SHA-256
digests are computed on the exact clean deliverable bytes. The generated record
initializes all visual checks as ``unverified`` (validate_render_audit.py exits
with code 1) so the inspector only fills observed results and evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from validate_figure_spec import validate_path  # noqa: E402


AUDIT_SCHEMA = "academic-figure/RenderAudit@2"
DEFAULT_PENDING_EVIDENCE = "pending visual inspection"
REQUIRED_CHECKS = (
    "semantic_topology",
    "visible_text",
    "background",
    "layout",
    "style_fidelity",
    "accessibility",
)


def _strip_metadata_if_available(image_path: Path, *, require_clean: bool) -> bool:
    try:
        from clean_image_metadata import strip_image_metadata
    except ImportError as exc:
        msg = f"clean_image_metadata unavailable ({exc}); hashing image as-is"
        if require_clean:
            raise RuntimeError(msg) from exc
        print(f"Warning: {msg}", file=sys.stderr)
        return False

    strip_image_metadata(image_path)
    return True


def build_audit_skeleton(
    spec_path: Path,
    image_path: Path,
    *,
    revision: str = "r0",
    edits_used: int = 0,
    clean_metadata: bool = False,
    require_clean: bool = False,
    trusted_workspace_root: Path | None = None,
) -> dict[str, Any]:
    """Build a valid, unverified RenderAudit@2 record from *spec_path* and *image_path*."""

    spec_resolved = Path(spec_path).resolve()
    image_resolved = Path(image_path).resolve()
    if not spec_resolved.is_file():
        raise FileNotFoundError(f"Spec not found: {spec_resolved}")
    if not image_resolved.is_file():
        raise FileNotFoundError(f"Image not found: {image_resolved}")

    if clean_metadata or require_clean:
        _strip_metadata_if_available(image_resolved, require_clean=require_clean)

    spec_bytes = spec_resolved.read_bytes()
    spec = json.loads(spec_bytes.decode("utf-8"))
    if not isinstance(spec, dict):
        raise ValueError("FigureSpec root must be a JSON object")

    image_bytes = image_resolved.read_bytes()
    spec_report = validate_path(
        spec_resolved,
        render_ready=trusted_workspace_root is not None,
        trusted_workspace_root=trusted_workspace_root,
    )

    topology = spec.get("topology") if isinstance(spec.get("topology"), dict) else {}
    components = topology.get("components") if isinstance(topology.get("components"), list) else []
    connections = topology.get("connections") if isinstance(topology.get("connections"), list) else []

    nodes = []
    for comp in components:
        if not isinstance(comp, dict):
            continue
        comp_id = comp.get("id")
        if isinstance(comp_id, str) and comp_id.strip():
            nodes.append(
                {
                    "id": comp_id,
                    "status": "unverified",
                    "evidence": DEFAULT_PENDING_EVIDENCE,
                }
            )

    edges = []
    for index, conn in enumerate(connections, start=1):
        if not isinstance(conn, dict):
            continue
        edge_id = conn.get("id")
        if not isinstance(edge_id, str) or not edge_id.strip():
            edge_id = f"edge_{index:03d}"
        edges.append(
            {
                "id": edge_id,
                "from": conn.get("from", ""),
                "to": conn.get("to", ""),
                "kind": conn.get("kind", ""),
                "direction": conn.get("direction", "unspecified"),
                "line": conn.get("line", "unspecified"),
                "label": conn.get("label", ""),
                "status": "unverified",
                "evidence": DEFAULT_PENDING_EVIDENCE,
            }
        )

    edits_clamped = max(0, min(2, int(edits_used)))
    return {
        "schema": AUDIT_SCHEMA,
        "figure_id": spec.get("figure_id", ""),
        "render_revision": revision,
        "image_path": str(image_resolved),
        "image_sha256": hashlib.sha256(image_bytes).hexdigest(),
        "spec_sha256": hashlib.sha256(spec_bytes).hexdigest(),
        "spec_validation": {"status": "pass" if spec_report.ok else "fail"},
        "image_inspection": {"status": "unverified", "evidence": DEFAULT_PENDING_EVIDENCE},
        "nodes": nodes,
        "edges": edges,
        "checks": {
            name: {"status": "unverified", "evidence": DEFAULT_PENDING_EVIDENCE}
            for name in REQUIRED_CHECKS
        },
        "pass": False,
        "defects": [],
        "targeted_edit": None,
        "semantic_edits_used": edits_clamped,
        "semantic_edits_remaining": max(0, 2 - edits_clamped),
        "residual_risks": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", required=True, type=Path, help="FigureSpec@1 JSON path")
    parser.add_argument("--image", required=True, type=Path, help="Rendered image path")
    parser.add_argument("--out", required=True, type=Path, help="Output RenderAudit@2 JSON path")
    parser.add_argument("--revision", default="r0", help="Render revision label (default: r0)")
    parser.add_argument("--edits-used", type=int, default=0, help="Semantic edits already used (0..2)")
    parser.add_argument(
        "--clean-metadata",
        action="store_true",
        help="Strip image provenance metadata in place before hashing (warns if Pillow missing)",
    )
    parser.add_argument(
        "--require-clean",
        action="store_true",
        help="Fail with exit 2 if metadata stripping cannot run",
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=None,
        help="Optional trusted workspace root to run render-ready spec validation",
    )
    args = parser.parse_args(argv)

    try:
        record = build_audit_skeleton(
            args.spec,
            args.image,
            revision=args.revision,
            edits_used=args.edits_used,
            clean_metadata=args.clean_metadata,
            require_clean=args.require_clean,
            trusted_workspace_root=args.workspace_root,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Initialized {out_path} (nodes={len(record['nodes'])}, edges={len(record['edges'])}, "
        f"spec_validation={record['spec_validation']['status']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
