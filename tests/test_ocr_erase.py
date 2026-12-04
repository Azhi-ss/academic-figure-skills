from __future__ import annotations

import importlib.util
import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "fig-pptx" / "scripts"


def load(name: str):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_minimal_png(width: int, height: int, rgb: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    """Create a valid uncompressed RGB PNG using only Python stdlib."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(rgb) * width
    raw = row * height
    idat = zlib.compress(raw)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class OcrEraseUnitTests(unittest.TestCase):
    def test_extract_spec_strings_and_align(self) -> None:
        ocr = load("ocr_erase.py")
        spec = {
            "visible_text": ["fixed policy π₀", "evaluate h(·)", "(a) Standard BO"],
            "zones": [
                {
                    "title": "Agentic BO",
                    "nodes": [{"label": "GP surrogate + acquisition α"}],
                }
            ],
            "edges": [{"label": "reconfigure c_t"}],
        }
        strings = ocr.extract_spec_strings(spec)
        self.assertIn("fixed policy π₀", strings)
        self.assertIn("GP surrogate + acquisition α", strings)
        self.assertIn("reconfigure c_t", strings)

        boxes = [
            {"text": "fixed policy IIo", "bbox": [10, 10, 120, 24], "confidence": 0.9},
            {"text": "（a） Standard BO", "bbox": [10, 200, 140, 24], "confidence": 0.95},
            {"text": "GP surrogate + acquisition a", "bbox": [10, 60, 260, 24], "confidence": 0.92},
            {"text": "unrelated noise", "bbox": [10, 300, 80, 20], "confidence": 0.8},
        ]
        matched = ocr.align_boxes_with_spec(boxes, strings)
        self.assertEqual(3, matched)
        self.assertEqual("fixed policy π₀", boxes[0]["text"])
        self.assertEqual("fixed policy IIo", boxes[0]["ocr_raw"])
        self.assertEqual("(a) Standard BO", boxes[1]["text"])
        self.assertEqual("GP surrogate + acquisition α", boxes[2]["text"])
        self.assertEqual("unrelated noise", boxes[3]["text"])

    def test_pick_font_scans_system_dirs_without_fc_list(self) -> None:
        fonts = load("pick_font.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "HelveticaNeue.ttc").write_bytes(b"")
            (root / "PingFang.ttc").write_bytes(b"")
            fams = fonts.scan_system_font_families([root])
        self.assertEqual("Helvetica Neue", fonts.choose("technical", fams))
        self.assertEqual("PingFang SC", fonts.choose("technical", fams, require_cjk=True))

    def test_compose_pptx_stdlib_writer_produces_valid_openxml(self) -> None:
        compose = load("compose_pptx.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bg = root / "clean.png"
            bg.write_bytes(_make_minimal_png(160, 90, (245, 248, 252)))
            layout_path = root / "layout.json"
            layout_path.write_text(
                json.dumps(
                    {
                        "units": "fraction",
                        "ref_width": 160,
                        "ref_height": 90,
                        "background": "clean.png",
                        "texts": [
                            {
                                "text": "Hello World",
                                "x": 0.1,
                                "y": 0.1,
                                "w": 0.5,
                                "h": 0.2,
                                "source_bbox": [16, 9, 80, 18],
                                "size_px": 14,
                                "color": "#1E293B",
                                "bold": True,
                                "align": "center",
                                "valign": "middle",
                                "font": "Helvetica Neue",
                            },
                            {
                                "runs": [
                                    {"text": "x", "italic": True},
                                    {"text": "t+1", "subscript": True},
                                ],
                                "x": 0.2,
                                "y": 0.5,
                                "w": 0.3,
                                "h": 0.2,
                                "source_bbox": [32, 45, 48, 18],
                                "size_px": 14,
                                "color": "#0F172A",
                                "font": "Helvetica Neue",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            out_pptx = root / "out.pptx"
            deck = compose._load_deck(layout_path)
            compose._build_pptx_stdlib(deck, out_pptx)

            self.assertTrue(out_pptx.is_file())
            with zipfile.ZipFile(out_pptx) as zf:
                names = set(zf.namelist())
                self.assertIn("[Content_Types].xml", names)
                self.assertIn("ppt/presentation.xml", names)
                self.assertIn("ppt/slides/slide1.xml", names)
                self.assertIn("ppt/media/image1.png", names)
                slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
                self.assertIn("Hello World", slide_xml)
                self.assertIn('baseline="-25000"', slide_xml)
                self.assertNotIn("outerShdw", slide_xml)

    def test_layout_guard_reads_png_and_allows_rotated_text(self) -> None:
        guard = load("layout_guard.py")
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "img.png"
            png.write_bytes(_make_minimal_png(320, 180))
            self.assertEqual((320, 180), guard._image_dimensions(png))

        slide = {
            "texts": [
                {
                    "text": "observe",
                    "rotated": True,
                    "source_bbox": [1260, 451, 34, 104],
                    "size_px": 22,
                    "x": 0.9,
                    "y": 0.58,
                    "w": 0.025,
                    "h": 0.135,
                }
            ]
        }
        warnings = guard._check_text_styles(1, slide, 768, 768 / 96 * 72, 6, 0.85, False)
        self.assertEqual([], warnings)

    def test_compose_svg_embeds_png_and_vector_runs(self) -> None:
        compose_svg = load("compose_svg.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bg = root / "clean.png"
            bg.write_bytes(_make_minimal_png(200, 100, (250, 250, 255)))
            layout_path = root / "layout.json"
            layout_path.write_text(
                json.dumps(
                    {
                        "units": "fraction",
                        "ref_width": 200,
                        "ref_height": 100,
                        "background": "clean.png",
                        "texts": [
                            {
                                "text": "Agentic BO",
                                "x": 0.1,
                                "y": 0.1,
                                "w": 0.4,
                                "h": 0.2,
                                "size_px": 16,
                                "color": "#1E293B",
                                "bold": True,
                                "align": "center",
                                "valign": "middle",
                                "font": "Helvetica Neue",
                            },
                            {
                                "runs": [
                                    {"text": "x", "italic": True},
                                    {"text": "t+1", "subscript": True},
                                ],
                                "x": 0.6,
                                "y": 0.4,
                                "w": 0.2,
                                "h": 0.2,
                                "size_px": 14,
                                "color": "#0F172A",
                                "font": "Helvetica Neue",
                            },
                            {
                                "text": "observe",
                                "rotated": True,
                                "x": 0.85,
                                "y": 0.2,
                                "w": 0.1,
                                "h": 0.6,
                                "size_px": 12,
                                "color": "#000000",
                                "font": "Helvetica Neue",
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            out_svg = root / "figure.svg"
            rc = compose_svg.main([str(layout_path), str(out_svg)])
            self.assertEqual(0, rc)
            svg_text = out_svg.read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", svg_text)
            self.assertIn("Agentic BO", svg_text)
            self.assertIn('baseline-shift="sub"', svg_text)
            self.assertIn("rotate(-90", svg_text)


if __name__ == "__main__":
    unittest.main()
