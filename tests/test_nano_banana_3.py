from __future__ import annotations

import importlib.util
import json
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIG_DRAW_SCRIPTS = ROOT / "fig-draw" / "scripts"
FIG_PPTX_SCRIPTS = ROOT / "fig-pptx" / "scripts"
for p in (FIG_DRAW_SCRIPTS, FIG_PPTX_SCRIPTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import compose_pptx  # noqa: E402
import compose_svg  # noqa: E402
import nano_banana  # noqa: E402
import nb3_layers  # noqa: E402
import ocr_erase  # noqa: E402
from validate_figure_spec import validate_spec  # noqa: E402


def _make_rgba_png(width: int, height: int, fill_rgba: tuple[int, int, int, int], patches: list[tuple[int, int, int, int, tuple[int, int, int, int]]], out: Path) -> Path:
    buf = bytearray(bytes(fill_rgba) * (width * height))
    for x0, y0, pw, ph, rgba in patches:
        row_bytes = bytes(rgba) * pw
        for y in range(y0, y0 + ph):
            off = (y * width + x0) * 4
            buf[off : off + pw * 4] = row_bytes
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(buf[y * stride : (y + 1) * stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    out.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b""))
    return out


def _valid_nb3_spec(workspace: Path) -> dict:
    return {
        "schema": "academic-figure/FigureSpec@1",
        "figure_id": "nb3_unit_test",
        "plan_revision": "1",
        "sources": [{"kind": "paper", "uri_or_path": "paper.md", "evidence": "Sec 3"}],
        "prompt": "Create a clean pastel airy diagram showing Encoder feeding Decoder.",
        "aspect_ratio": "4:1",
        "final_width_mm": 183,
        "visible_text": ["Encoder", "Decoder", "Latent zₜ"],
        "layout": {"composition": "pipeline", "hero": "enc", "reading_order": ["enc", "dec"]},
        "topology": {
            "components": [
                {"id": "enc", "label": "Encoder"},
                {"id": "dec", "label": "Decoder"},
            ],
            "connections": [
                {"id": "c1", "from": "enc", "to": "dec", "kind": "executed", "direction": "forward", "label": "Latent zₜ"}
            ],
        },
        "style_profile": "pastel-airy-ui",
        "style_preset": "现代柔彩空气风",
        "style_source": "default",
        "style_selection": "waived",
        "style_grammar": {"marks": "rounded cards"},
        "semantic_color_roles": {"core": {"fill": "#DBE7FB", "outline": "#1E2B58"}},
        "reference_images": [],
        "must_not_claim": [],
        "forbidden_connections": [],
        "negative_constraints": ["no top banner"],
        "prompt_review": "waived",
        "render_config": {
            "model": "gemini-nano-banana-3",
            "api_version": "v1beta",
            "task": "generate",
            "background": "transparent",
            "image_size": "2K",
            "upscale_target": "8K",
            "named_font": "Plus Jakarta Sans",
        },
        "workspace_root": str(workspace),
        "output_path": str(workspace / "fig.png"),
    }


class NanoBanana3IntegrationTests(unittest.TestCase):
    def test_14_aspect_ratios_and_render_config_guardrails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            spec = _valid_nb3_spec(ws)
            rep = validate_spec(spec, render_ready=True, trusted_workspace_root=ws)
            self.assertTrue(rep.ok, rep.to_dict())

            # Trap 1: transparent + .jpg
            bad_jpg = dict(spec, output_path=str(ws / "fig.jpg"))
            rep_jpg = validate_spec(bad_jpg)
            self.assertIn("render_config.transparent_requires_png_or_svg", {d.code for d in rep_jpg.errors})

            # Trap 2: api_version=v1 with transparent
            bad_v1 = dict(spec, render_config=dict(spec["render_config"], api_version="v1"))
            rep_v1 = validate_spec(bad_v1)
            self.assertIn("render_config.v1_api_unsupported_feature", {d.code for d in rep_v1.errors})

            # Trap 3: custom WxH pixel size with non-custom aspect_ratio
            bad_px = dict(spec, render_config=dict(spec["render_config"], image_size="2048x1024"))
            rep_px = validate_spec(bad_px)
            self.assertIn("render_config.custom_size_aspect_conflict", {d.code for d in rep_px.errors})

            # Trap 4: direct 8K draft emits cost warning
            warn_8k = dict(spec, render_config=dict(spec["render_config"], image_size="8K"))
            rep_8k = validate_spec(warn_8k)
            self.assertTrue(rep_8k.ok)
            self.assertIn("render_config.direct_highres_draft_cost", {d.code for d in rep_8k.warnings})

    def test_lossless_mask_and_8k_dpi_planner(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            mask_p = ws / "mask.png"
            meta = nano_banana.build_lossless_mask_png(320, 180, [[40, 30, 80, 40]], mask_p, pad_px=2)
            self.assertEqual((320, 180, "png"), nano_banana.read_image_dimensions(mask_p))
            self.assertGreater(meta["editable_area_ratio"], 0.05)

            plan = nano_banana.plan_print_resolution(183.0, "16:9", target_dpi=600)
            self.assertEqual("8K", plan["recommended_upscale_target"])
            self.assertGreater(plan["tiers"]["8K"]["effective_dpi"], 1000.0)

    def test_rgba_transparent_erasure_preserves_alpha(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            src = _make_rgba_png(
                240,
                120,
                (0, 0, 0, 0),
                [
                    (20, 20, 90, 60, (219, 231, 251, 255)),
                    (35, 40, 50, 18, (30, 43, 88, 255)),   # text inside opaque card
                    (140, 45, 70, 18, (126, 87, 194, 255)),  # floating text over alpha=0!
                ],
                ws / "src.png",
            )
            bjson = ws / "boxes.json"
            bjson.write_text(
                json.dumps(
                    {
                        "boxes": [
                            {"text": "Encoder", "confidence": 0.96, "bbox": [35, 40, 50, 18]},
                            {"text": "Latent zt", "confidence": 0.92, "bbox": [140, 45, 70, 18]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            clean = ws / "clean.png"
            layout, rep = ocr_erase.erase_and_build_layout(
                src,
                clean,
                backend="boxes-json",
                boxes_json=bjson,
                font="Helvetica Neue",
            )
            self.assertEqual(1, rep["transparent_erased"])
            self.assertEqual(1, rep["solid_erased"])
            decoded = nb3_layers._read_png_alpha_mask_stdlib(clean)
            assert decoded is not None
            _, _, alpha_rows = decoded
            self.assertEqual(0, alpha_rows[5][5])
            self.assertEqual(0, alpha_rows[52][165])  # floating text erased back to pure alpha=0!
            self.assertEqual(255, alpha_rows[48][50])  # card interior stays opaque!

    def test_multilayer_bundle_and_svg_layering_to_pptx(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            spec = _valid_nb3_spec(ws)
            spec_p = ws / "spec.json"
            spec_p.write_text(json.dumps(spec), encoding="utf-8")

            l0 = _make_rgba_png(320, 180, (255, 255, 255, 255), [(10, 10, 300, 160, (227, 242, 253, 255))], ws / "00_bg.png")
            l1 = _make_rgba_png(320, 180, (0, 0, 0, 0), [(30, 50, 100, 70, (255, 255, 255, 255)), (190, 50, 100, 70, (250, 232, 220, 255))], ws / "01_cards.png")
            l2 = _make_rgba_png(320, 180, (0, 0, 0, 0), [(50, 75, 60, 18, (30, 43, 88, 255)), (210, 75, 60, 18, (30, 43, 88, 255))], ws / "02_typography.png")
            bmap = ws / "bmap.json"
            bmap.write_text(
                json.dumps(
                    {
                        "02_typography.png": [
                            {"text": "Encoder", "confidence": 0.98, "bbox": [50, 75, 60, 18]},
                            {"text": "Decodr", "confidence": 0.90, "bbox": [210, 75, 60, 18]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            out_bundle = ws / "bundle_out"
            res = nb3_layers.ingest_decomposed_layers(
                [l0, l1, l2],
                out_bundle,
                spec_path=spec_p,
                font="Helvetica Neue",
                boxes_map_json=bmap,
            )
            self.assertEqual(2, res["visual_layers_kept"])
            self.assertEqual(2, res["live_text_boxes"])
            with zipfile.ZipFile(out_bundle / "figure.pptx") as zf:
                sxml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn("Decoder", sxml)
            import xml.etree.ElementTree as ET
            sroot = ET.fromstring(sxml)
            pic_count = sum(1 for el in sroot.iter() if el.tag.rsplit("}", 1)[-1] == "pic")
            self.assertEqual(2, pic_count)

            # Test SVG_LAYERING ingestion & alignment
            raw_svg = ws / "nb3.svg"
            raw_svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180">'
                '<g id="zones"><rect x="10" y="10" width="300" height="160" fill="#E3F2FD"/></g>'
                '<g id="nodes"><rect x="30" y="50" width="100" height="70" fill="#FFFFFF"/>'
                '<text x="80" y="90" font-size="18" text-anchor="middle">Encodr</text>'
                '<text x="160" y="90" font-size="16" text-anchor="middle">Latent zt</text></g>'
                "</svg>",
                encoding="utf-8",
            )
            svg_res = nb3_layers.ingest_nb3_svg(
                raw_svg,
                ws / "clean.svg",
                spec_path=spec_p,
                out_pptx_path=ws / "from_svg.pptx",
                font="Helvetica Neue",
            )
            self.assertEqual(2, svg_res["pptx_visual_layers"])
            cleaned_svg_str = (ws / "clean.svg").read_text(encoding="utf-8")
            self.assertIn("Encoder", cleaned_svg_str)
            self.assertIn("Latent zₜ", cleaned_svg_str)


if __name__ == "__main__":
    unittest.main()
