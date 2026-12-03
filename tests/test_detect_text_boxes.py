from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
    from PIL import Image, ImageDraw
except ImportError:  # pragma: no cover
    np = None
    Image = None
    ImageDraw = None


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "fig-pptx" / "scripts"


def load(name: str):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(name.replace(".py", ""), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProbeSolidCanvasTests(unittest.TestCase):
    def test_parse_hex_and_solid_canvas_helper(self) -> None:
        probe = load("probe_palette.py")
        solid_pixels = [(255, 255, 255)] * 100
        solid, canvas_hex, dev = probe._detect_solid_canvas(solid_pixels, 10, 10)
        self.assertTrue(solid)
        self.assertEqual("#ffffff", canvas_hex)
        self.assertEqual(0, dev)

        noisy_pixels = [(255, 255, 255)] * 90 + [(20, 20, 20)] * 10
        solid_noisy, canvas_noisy, dev_noisy = probe._detect_solid_canvas(noisy_pixels, 10, 10)
        self.assertFalse(solid_noisy)
        self.assertIsNone(canvas_noisy)
        self.assertGreater(dev_noisy, 8)


@unittest.skipIf(Image is None or np is None, "Pillow/numpy not installed in this Python interpreter")
class DetectTextBoxesTests(unittest.TestCase):
    def test_detects_erased_text_regions_and_samples_color(self) -> None:
        detect = load("detect_text_boxes.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean_path = root / "clean.png"
            source_path = root / "source.png"

            clean_img = Image.new("RGB", (240, 120), (255, 255, 255))
            clean_img.save(clean_path)

            src_img = clean_img.copy()
            draw = ImageDraw.Draw(src_img)
            draw.rectangle([20, 20, 80, 36], fill=(20, 40, 80))
            draw.rectangle([120, 65, 200, 82], fill=(180, 30, 30))
            src_img.save(source_path)

            layout = detect.extract_text_boxes(
                source_path,
                clean_path,
                font="Helvetica Neue",
                solid_canvas=True,
            )

        self.assertEqual("fraction", layout["units"])
        self.assertEqual(240, layout["ref_width"])
        self.assertEqual(120, layout["ref_height"])
        self.assertEqual("clean.png", layout["background"])
        self.assertNotIn("frame", layout)
        self.assertEqual(2, len(layout["texts"]))
        first, second = layout["texts"]
        self.assertEqual("TODO", first["text"])
        self.assertEqual("Helvetica Neue", first["font"])
        self.assertGreater(second["source_bbox"][1], first["source_bbox"][1])


if __name__ == "__main__":
    unittest.main()
