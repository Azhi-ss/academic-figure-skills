"""Checks for the fig-pptx script fixes."""

import contextlib
import importlib.util
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None

try:
    import pptx  # noqa: F401
    HAS_PPTX = True
except ImportError:  # pragma: no cover
    HAS_PPTX = False

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "fig-pptx" / "scripts"


def load(name):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fig2PptxFixes(unittest.TestCase):
    def test_comic_font_does_not_fall_back(self):
        fonts = load("pick_font.py")
        self.assertEqual(fonts.choose("comic", ["Liberation Sans", "Comic Neue"]), "Comic Neue")
        with self.assertRaises(SystemExit) as caught:
            fonts.choose("comic", ["Liberation Sans"])
        self.assertIn("Comic Neue", str(caught.exception))

    @unittest.skipIf(Image is None, "Pillow not installed in this Python interpreter")
    def test_probe_reports_original_size(self):
        probe = load("probe_palette.py")
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "slide.png"
            Image.new("RGB", (800, 400), (255, 255, 255)).save(image)
            result = probe.analyze(image)
        self.assertEqual(result["size"], [800, 400])
        self.assertLess(result["sample_size"][0], 800)

    def test_padded_text_box_is_not_a_half_resolution_error(self):
        guard = load("layout_guard.py")
        slide = {"texts": [{
            "text": "Title",
            "source_bbox": [10, 10, 200, 32],
            "size_px": 18,
            "x": 10 / 400, "y": 10 / 200, "w": 200 / 400, "h": 32 / 200,
        }]}
        warnings = guard._check_text_styles(1, slide, 200, 200 / 96 * 72, 6, 0.85, False)
        self.assertFalse(any("twice" in item for item in warnings))

        slide["texts"][0]["size_px"] = 16
        slide["texts"][0]["source_bbox"] = [10, 10, 200, 32]
        warnings = guard._check_text_styles(1, slide, 200, 200 / 96 * 72, 6, 0.85, False)
        self.assertTrue(any("twice" in item for item in warnings))

    def test_slide_size_follows_source_pixels(self):
        compose = load("compose_pptx.py")
        with tempfile.TemporaryDirectory() as tmp:
            layout = Path(tmp) / "layout.json"
            layout.write_text(
                '{"ref_width": 960, "ref_height": 480, "units": "fraction", "texts": []}'
            )
            deck = compose._load_deck(layout)
        self.assertEqual(deck["slide_width_in"], 10)
        self.assertEqual(deck["slide_height_in"], 5)

    @unittest.skipIf(not HAS_PPTX, "python-pptx not installed in this Python interpreter")
    def test_text_box_has_no_theme_shadow(self):
        compose = load("compose_pptx.py")
        families = compose._installed_families()
        if not families:
            self.skipTest("fc-list returned no fonts")
        font = "liberation sans" if "liberation sans" in families else sorted(families)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = root / "layout.json"
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "texts": [{
                    "text": "Hi", "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.3,
                    "source_bbox": [10, 20, 48, 28], "size_px": 18,
                    "font": font, "color": "#111111",
                }],
            }))
            out = root / "out.pptx"
            compose.build_pptx(compose._load_deck(layout), out)
            with zipfile.ZipFile(out) as zf:
                slide = zf.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertNotIn("effectRef", slide)
        self.assertNotIn("outerShdw", slide)
        self.assertIn("Hi", slide)

    def test_cjk_font_does_not_fall_back_to_latin_sans(self):
        fonts = load("pick_font.py")
        self.assertEqual(
            fonts.choose("technical", ["Liberation Sans", "Noto Sans CJK SC"], require_cjk=True),
            "Noto Sans CJK SC",
        )
        self.assertEqual(
            fonts.choose("technical", ["Liberation Sans", "WenQuanYi Micro Hei"], require_cjk=True),
            "WenQuanYi Micro Hei",
        )
        self.assertEqual(
            fonts.choose("technical", ["Helvetica Neue", "PingFang SC"], require_cjk=True),
            "PingFang SC",
        )
        self.assertTrue(fonts.has_cjk("中文测试"))
        with self.assertRaises(SystemExit) as caught:
            fonts.choose("technical", ["Liberation Sans", "DejaVu Sans"], require_cjk=True)
        self.assertIn("CJK", str(caught.exception))
        # Without --cjk the previous Latin preference is unchanged.
        self.assertEqual(fonts.choose("technical", ["Liberation Sans", "Noto Sans CJK SC"]), "Liberation Sans")

    @unittest.skipIf(not HAS_PPTX, "python-pptx not installed in this Python interpreter")
    def test_subscript_run_is_written(self):
        compose = load("compose_pptx.py")
        families = compose._installed_families()
        if not families:
            self.skipTest("fc-list returned no fonts")
        font = "liberation sans" if "liberation sans" in families else sorted(families)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = root / "layout.json"
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "texts": [{
                    "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.3,
                    "source_bbox": [10, 20, 48, 28], "size_px": 18,
                    "font": font, "color": "#111111",
                    "runs": [
                        {"text": "F", "italic": True},
                        {"text": "θ", "italic": True, "subscript": True},
                    ],
                }],
            }))
            out = root / "out.pptx"
            compose.build_pptx(compose._load_deck(layout), out)
            with zipfile.ZipFile(out) as zf:
                slide = zf.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertIn('baseline="-25000"', slide)
        self.assertIn("F", slide)
        self.assertIn("θ", slide)
        sizes = [int(value) for value in re.findall(r'\bsz="(\d+)"', slide)]
        self.assertGreaterEqual(len(sizes), 2)
        self.assertLess(min(sizes), max(sizes))

    @unittest.skipIf(not HAS_PPTX, "python-pptx not installed in this Python interpreter")
    def test_superscript_baseline_is_written(self):
        compose = load("compose_pptx.py")
        families = compose._installed_families()
        if not families:
            self.skipTest("fc-list returned no fonts")
        font = "liberation sans" if "liberation sans" in families else sorted(families)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = root / "layout.json"
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "texts": [{
                    "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.3,
                    "source_bbox": [10, 20, 48, 28], "size_px": 18,
                    "font": font, "color": "#111111",
                    "runs": [
                        {"text": "x", "italic": True},
                        {"text": "2", "superscript": True, "size_px": 12},
                    ],
                }],
            }))
            out = root / "out.pptx"
            compose.build_pptx(compose._load_deck(layout), out)
            with zipfile.ZipFile(out) as zf:
                slide = zf.read("ppt/slides/slide1.xml").decode("utf-8")
        self.assertIn('baseline="30000"', slide)
        # size_px 12 on a 96px-tall slide is 9pt and must not be shrunk again.
        self.assertIn('sz="900"', slide)

    def test_icon_tiles_are_rejected_and_slice_script_is_gone(self):
        self.assertFalse((SCRIPTS / "slice_grid.py").exists())
        compose = load("compose_pptx.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            layout = root / "layout.json"
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "icons": [{"file": "icons/ic.png", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}],
                "texts": [],
            }))
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as caught:
                    compose.build_pptx(compose._load_deck(layout), root / "out.pptx")
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("icons[]", err.getvalue())

    @unittest.skipIf(Image is None or not HAS_PPTX, "Pillow/python-pptx not installed in this Python interpreter")
    def test_complete_frame_and_text_still_compose(self):
        compose = load("compose_pptx.py")
        families = compose._installed_families()
        if not families:
            self.skipTest("fc-list returned no fonts")
        font = "liberation sans" if "liberation sans" in families else sorted(families)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = root / "frame.png"
            Image.new("RGBA", (96, 96), (255, 255, 255, 0)).save(frame)
            Image.new("RGB", (96, 96), (255, 255, 255)).save(root / "source.png")
            layout = root / "layout.json"
            bbox = [10, 20, 48, 28]
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "frame": "frame.png",
                "texts": [{
                    "text": "机制",
                    "x": bbox[0] / 96, "y": bbox[1] / 96,
                    "w": bbox[2] / 96, "h": bbox[3] / 96,
                    "source_bbox": bbox, "size_px": 18,
                    "font": font, "color": "#111111",
                }],
            }))
            out = root / "out.pptx"
            compose.build_pptx(compose._load_deck(layout), out)
            with zipfile.ZipFile(out) as zf:
                slide = zf.read("ppt/slides/slide1.xml").decode("utf-8")
            self.assertIn("机制", slide)
            self.assertIn("<p:pic>", slide)
            guard = subprocess.run(
                [sys.executable, str(SCRIPTS / "layout_guard.py"),
                 str(root / "source.png"), str(layout), "--strict"],
                capture_output=True, text=True,
            )
        self.assertEqual(guard.returncode, 0, guard.stderr)

    @unittest.skipIf(Image is None, "Pillow not installed in this Python interpreter")
    def test_layout_guard_rejects_icon_tiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.png"
            Image.new("RGB", (96, 96), (255, 255, 255)).save(source)
            layout = root / "layout.json"
            layout.write_text(json.dumps({
                "ref_width": 96, "ref_height": 96, "units": "fraction",
                "icons": [{
                    "file": "icons/ic.png", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2,
                    "source_bbox": [10, 10, 19, 19],
                }],
                "texts": [],
            }))
            guard = subprocess.run(
                [sys.executable, str(SCRIPTS / "layout_guard.py"),
                 str(source), str(layout), "--strict"],
                capture_output=True, text=True,
            )
        self.assertNotEqual(guard.returncode, 0)
        self.assertIn("icons[]", guard.stderr)


if __name__ == "__main__":
    unittest.main()
