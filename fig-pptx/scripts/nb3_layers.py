#!/usr/bin/env python3
"""Nano Banana 3 Multi-Layer RGBA & Layered-SVG (`SVG_LAYERING`) Ingestion Pipeline for fig-pptx.

Bridges Nano Banana 3's two native layering outputs directly into editable PowerPoint (`.pptx`)
and semantic layered SVG (`.svg`) with zero mandatory third-party Python dependencies:

1. `ingest-layers`: Takes 2-6 decomposed full-canvas RGBA PNG layers from Nano Banana 3
   (e.g., `00_bg_zones.png`, `01_cards.png`, `02_connectors.png`, `03_typography_alpha.png`):
   - Automatically detects whether a dedicated isolated typography RGBA layer is present
     (extracting live `texts[]` and omitting the raw raster text layer so inpainted lower
     layers stay 100% untouched), OR runs alpha-preserving `ocr_erase.py` on foreground
     layers that still carry embedded labels while preserving transparent `alpha=0` regions.
   - Aligns detected text against `FigureSpec@1` (`--spec`), validates via `layout_guard.py --strict`,
     and exports both multi-layer `.pptx` (each visual layer independently selectable/animatable!)
     and multi-group `.svg`.

2. `ingest-svg`: Takes a Nano Banana 3 `task="svg_layering"` (`image/svg+xml`) file:
   - Sanitizes XML, extracts `<g>` layers and `<text>`/`<tspan>` nodes (resolving ancestor
     `translate(...)` / `scale(...)` / `matrix(...)` transforms), aligns strings against
     `FigureSpec@1`, normalizes typography & Unicode/tspan subscripts, and writes a clean
     publication `.svg`.
   - Optionally converts the layered SVG into an editable multi-layer `.pptx` by rendering
     each text-stripped `<g>` visual layer into a lossless transparent RGBA PNG (via cached
     zero-dep macOS AppKit `NSImage` Swift helper, or `rsvg-convert`/`inkscape`/`cairosvg`)
     underneath native PowerPoint text boxes.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import compose_pptx  # noqa: E402
import compose_svg  # noqa: E402
import ocr_erase  # noqa: E402

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)


SWIFT_SVG_RASTER_SOURCE = r'''
import Foundation
import AppKit

func fail(_ msg: String) -> Never {
    fputs("Error: \(msg)\n", stderr)
    exit(2)
}

let args = CommandLine.arguments
if args.count < 5 {
    fail("Usage: svg_raster <in.svg> <out.png> <width> <height>")
}
let inPath = args[1]
let outPath = args[2]
guard let w = Int(args[3]), let h = Int(args[4]), w > 0, h > 0 else {
    fail("Invalid width/height")
}
let inURL = URL(fileURLWithPath: inPath)
let outURL = URL(fileURLWithPath: outPath)
guard let img = NSImage(contentsOf: inURL) else {
    fail("AppKit NSImage failed to parse SVG: \(inPath)")
}
guard let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil,
    pixelsWide: w,
    pixelsHigh: h,
    bitsPerSample: 8,
    samplesPerPixel: 4,
    hasAlpha: true,
    isPlanar: false,
    colorSpaceName: .deviceRGB,
    bytesPerRow: w * 4,
    bitsPerPixel: 32
) else {
    fail("Failed to allocate NSBitmapImageRep")
}
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
NSColor.clear.set()
NSRect(x: 0, y: 0, width: w, height: h).fill()
img.draw(in: NSRect(x: 0, y: 0, width: w, height: h))
NSGraphicsContext.restoreGraphicsState()
guard let pngData = rep.representation(using: .png, properties: [:]) else {
    fail("Failed to encode RGBA PNG")
}
do {
    try pngData.write(to: outURL)
} catch {
    fail("Failed to write PNG: \(error.localizedDescription)")
}
'''


def _swift_svg_raster_binary() -> Path:
    digest = hashlib.sha256(SWIFT_SVG_RASTER_SOURCE.encode("utf-8")).hexdigest()[:12]
    cache_dir = Path(tempfile.gettempdir()) / "fig_pptx_vision_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    bin_path = cache_dir / f"svg_raster_{digest}"
    if bin_path.is_file() and os.access(bin_path, os.X_OK):
        return bin_path

    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError("swiftc not available for macOS AppKit SVG rasterizer")

    src_path = cache_dir / f"svg_raster_{digest}.swift"
    src_path.write_text(SWIFT_SVG_RASTER_SOURCE, encoding="utf-8")
    tmp_bin = cache_dir / f"svg_raster_{digest}.{os.getpid()}.tmp"
    module_cache = cache_dir / "module_cache"
    module_cache.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [swiftc, "-O", "-module-cache-path", str(module_cache), str(src_path), "-o", str(tmp_bin)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to compile AppKit SVG rasterizer:\n{proc.stderr.strip()}")
    os.replace(tmp_bin, bin_path)
    return bin_path


def rasterize_svg_to_rgba_png(svg_path: Path, out_png: Path, width: int, height: int) -> str:
    """Rasterize an SVG layer to a transparent RGBA PNG (`AppKit` -> `rsvg-convert` -> `inkscape` -> `cairosvg`)."""

    out_png.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    if sys.platform == "darwin" and shutil.which("swiftc"):
        try:
            helper = _swift_svg_raster_binary()
            proc = subprocess.run(
                [str(helper), str(svg_path.resolve()), str(out_png.resolve()), str(width), str(height)],
                capture_output=True,
                text=True,
            )
            if proc.returncode == 0 and out_png.is_file():
                return "macos-appkit"
            errors.append(f"appkit: {proc.stderr.strip()}")
        except Exception as exc:
            errors.append(f"appkit: {exc}")

    rsvg = shutil.which("rsvg-convert") or (
        "/opt/homebrew/bin/rsvg-convert" if Path("/opt/homebrew/bin/rsvg-convert").is_file() else None
    )
    if rsvg:
        proc = subprocess.run(
            [rsvg, "-w", str(width), "-h", str(height), "-f", "png", "-o", str(out_png), str(svg_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and out_png.is_file():
            return "rsvg-convert"
        errors.append(f"rsvg-convert: {proc.stderr.strip()}")

    inkscape = shutil.which("inkscape")
    if inkscape:
        proc = subprocess.run(
            [
                inkscape,
                str(svg_path),
                "--export-type=png",
                f"--export-width={width}",
                f"--export-height={height}",
                "--export-background-opacity=0",
                f"--export-filename={out_png}",
            ],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and out_png.is_file():
            return "inkscape"
        errors.append(f"inkscape: {proc.stderr.strip()}")

    try:
        import cairosvg  # type: ignore

        cairosvg.svg2png(url=str(svg_path), write_to=str(out_png), output_width=width, output_height=height)
        if out_png.is_file():
            return "cairosvg"
    except Exception as exc:
        errors.append(f"cairosvg: {exc}")

    raise RuntimeError("No SVG-to-RGBA-PNG rasterizer succeeded: " + "; ".join(errors))


# ---------------------------------------------------------------------------
# Pure-stdlib PNG alpha decoder for isolated-typography layer classification
# ---------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _read_png_alpha_mask_stdlib(path: Path) -> tuple[int, int, list[bytearray]] | None:
    """Decode 8-bit RGBA PNG alpha channel using pure Python stdlib (`zlib` + `struct`)."""

    try:
        from PIL import Image
        import numpy as np

        with Image.open(path) as im:
            rgba = np.asarray(im.convert("RGBA"), dtype=np.uint8)
        h, w = rgba.shape[:2]
        return w, h, [bytearray(rgba[y, :, 3].tobytes()) for y in range(h)]
    except ImportError:
        pass

    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    pos = 8
    w = h = bit_depth = color_type = interlace = 0
    idat_chunks: list[bytes] = []
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", chunk[:13])
        elif ctype == b"IDAT":
            idat_chunks.append(chunk)
        elif ctype == b"IEND":
            break

    if bit_depth != 8 or interlace != 0 or color_type not in (2, 4, 6):
        return None
    bpp = {2: 3, 4: 2, 6: 4}[color_type]
    if color_type == 2:
        return w, h, [bytearray([255] * w) for _ in range(h)]

    raw = zlib.decompress(b"".join(idat_chunks))
    stride = w * bpp
    alpha_rows: list[bytearray] = []
    prev = bytearray(stride)
    offset = 0
    alpha_idx = bpp - 1
    for _y in range(h):
        ftype = raw[offset]
        scan = bytearray(raw[offset + 1 : offset + 1 + stride])
        offset += 1 + stride
        if ftype == 1:
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth(left, up, up_left)) & 0xFF
        prev = scan
        alpha_rows.append(bytearray(scan[i] for i in range(alpha_idx, stride, bpp)))
    return w, h, alpha_rows


def _non_text_opaque_ratio(path: Path, boxes: list[dict[str, Any]], pad: int = 6) -> float:
    """Fraction of canvas pixels outside expanded OCR boxes that are visible (`alpha >= 32`)."""

    decoded = _read_png_alpha_mask_stdlib(path)
    if decoded is None:
        return 1.0
    w, h, alpha_rows = decoded
    in_box = [bytearray(w) for _ in range(h)]
    for b in boxes:
        bx, by, bw, bh = [int(v) for v in b["bbox"]]
        x0 = max(0, bx - pad)
        y0 = max(0, by - pad)
        x1 = min(w, bx + bw + pad)
        y1 = min(h, by + bh + pad)
        if x1 > x0 and y1 > y0:
            span = b"\x01" * (x1 - x0)
            for y in range(y0, y1):
                in_box[y][x0:x1] = span

    outside_opaque = 0
    total = max(1, w * h)
    for y in range(h):
        arow = alpha_rows[y]
        brow = in_box[y]
        for x in range(w):
            if brow[x] == 0 and arow[x] >= 32:
                outside_opaque += 1
    return outside_opaque / float(total)


def _infer_layer_role(stem: str, index: int, total: int, is_text_only: bool) -> str:
    low = stem.lower()
    if is_text_only or any(k in low for k in ("text", "typo", "label", "font")):
        return "typography"
    if index == 0 or any(k in low for k in ("bg", "back", "canvas")):
        return "background"
    if any(k in low for k in ("zone", "region", "panel")):
        return "zones"
    if any(k in low for k in ("arrow", "conn", "edge", "wire")):
        return "connectors"
    return "foreground"


def ingest_decomposed_layers(
    layer_paths: list[Path],
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    font: str = "Helvetica Neue",
    ocr_backend: str = "auto",
    erase_engine: str = "auto",
    boxes_map_json: Path | None = None,
    export_pptx: bool = True,
    export_svg: bool = True,
) -> dict[str, Any]:
    """Ingest 2-6 Nano Banana 3 decomposed RGBA PNG layers into multi-layer PPTX + SVG."""

    if not layer_paths:
        raise ValueError("At least one layer PNG is required")
    out_dir.mkdir(parents=True, exist_ok=True)
    ref_w, ref_h = ocr_erase._image_dimensions_stdlib(layer_paths[0])

    has_boxes_map = boxes_map_json is not None and boxes_map_json.is_file()
    precomputed_map: dict[str, Any] = {}
    if has_boxes_map:
        precomputed_map = json.loads(boxes_map_json.read_text(encoding="utf-8"))  # type: ignore[union-attr]

    visual_layers: list[dict[str, Any]] = []
    all_texts: list[dict[str, Any]] = []
    layer_reports: list[dict[str, Any]] = []

    for idx, lpath in enumerate(layer_paths):
        lw, lh = ocr_erase._image_dimensions_stdlib(lpath)
        if (lw, lh) != (ref_w, ref_h):
            raise ValueError(
                f"Layer {lpath.name} dimensions ({lw}x{lh}) do not match layer 0 ({ref_w}x{ref_h})"
            )

        # Determine OCR boxes for this layer
        boxes_tmp: Path | None = None
        backend_for_layer = ocr_backend
        if has_boxes_map:
            if lpath.name in precomputed_map:
                layer_boxes = precomputed_map[lpath.name]
            elif str(idx) in precomputed_map:
                layer_boxes = precomputed_map[str(idx)]
            else:
                layer_boxes = []
            fd, tmp_name = tempfile.mkstemp(suffix=".json")
            os.close(fd)
            boxes_tmp = Path(tmp_name)
            boxes_tmp.write_text(json.dumps({"boxes": layer_boxes}), encoding="utf-8")
            backend_for_layer = "boxes-json"

        try:
            _w, _h, raw_boxes, used_backend = ocr_erase.detect_ocr_boxes(
                lpath,
                backend=backend_for_layer,
                boxes_json=boxes_tmp,
            )
            valid_boxes = [
                b
                for b in raw_boxes
                if str(b.get("text", "")).strip()
                and float(b.get("confidence", 1.0)) >= 0.25
                and b["bbox"][2] >= 4
                and b["bbox"][3] >= 6
            ]

            non_text_cov = _non_text_opaque_ratio(lpath, valid_boxes) if valid_boxes else 1.0
            low_name = lpath.stem.lower()
            explicit_text_layer = any(k in low_name for k in ("typography", "text_only", "text_layer", "labels_only"))
            is_isolated_text_layer = bool(valid_boxes) and (non_text_cov < 0.025 or explicit_text_layer)

            role = _infer_layer_role(lpath.stem, idx, len(layer_paths), is_isolated_text_layer)

            if is_isolated_text_layer:
                tmp_clean = out_dir / f".tmp_text_clean_{idx:02d}.png"
                sub_layout, sub_rep = ocr_erase.erase_and_build_layout(
                    lpath,
                    tmp_clean,
                    backend=backend_for_layer,
                    erase_engine=erase_engine,
                    font=font,
                    spec_path=spec_path,
                    boxes_json=boxes_tmp,
                )
                tmp_clean.unlink(missing_ok=True)
                all_texts.extend(sub_layout["texts"])
                layer_reports.append(
                    {
                        "layer": lpath.name,
                        "role": "typography",
                        "action": "converted_to_live_texts_and_dropped_raster",
                        "boxes": len(sub_layout["texts"]),
                        "non_text_opaque_ratio": round(non_text_cov, 5),
                    }
                )
            elif valid_boxes:
                clean_name = f"layer_{idx:02d}_{lpath.stem}_clean.png"
                clean_out = out_dir / clean_name
                sub_layout, sub_rep = ocr_erase.erase_and_build_layout(
                    lpath,
                    clean_out,
                    backend=backend_for_layer,
                    erase_engine=erase_engine,
                    font=font,
                    spec_path=spec_path,
                    boxes_json=boxes_tmp,
                )
                all_texts.extend(sub_layout["texts"])
                visual_layers.append(
                    {
                        "id": f"layer_{idx:02d}",
                        "name": lpath.stem,
                        "role": role,
                        "file": clean_name,
                        "x": 0.0,
                        "y": 0.0,
                        "w": 1.0,
                        "h": 1.0,
                        "source_bbox": [0, 0, ref_w, ref_h],
                    }
                )
                layer_reports.append(
                    {
                        "layer": lpath.name,
                        "role": role,
                        "action": "alpha_preserved_text_erased",
                        "boxes": len(sub_layout["texts"]),
                        "transparent_erased": sub_rep.get("transparent_erased", 0),
                        "solid_erased": sub_rep.get("solid_erased", 0),
                        "inpaint_erased": sub_rep.get("inpaint_erased", 0),
                    }
                )
            else:
                copied_name = f"layer_{idx:02d}_{lpath.name}"
                copied_out = out_dir / copied_name
                if lpath.resolve() != copied_out.resolve():
                    shutil.copy2(lpath, copied_out)
                visual_layers.append(
                    {
                        "id": f"layer_{idx:02d}",
                        "name": lpath.stem,
                        "role": role,
                        "file": copied_name,
                        "x": 0.0,
                        "y": 0.0,
                        "w": 1.0,
                        "h": 1.0,
                        "source_bbox": [0, 0, ref_w, ref_h],
                    }
                )
                layer_reports.append(
                    {
                        "layer": lpath.name,
                        "role": role,
                        "action": "kept_intact_rgba",
                        "boxes": 0,
                    }
                )
        finally:
            if boxes_tmp is not None:
                boxes_tmp.unlink(missing_ok=True)

    # Deduplicate overlapping texts extracted across layers (keep highest size/later layer)
    deduped_texts: list[dict[str, Any]] = []
    for cand in all_texts:
        cb = cand["source_bbox"]
        cx = cb[0] + cb[2] / 2.0
        cy = cb[1] + cb[3] / 2.0
        dup = False
        for existing in deduped_texts:
            eb = existing["source_bbox"]
            ex = eb[0] + eb[2] / 2.0
            ey = eb[1] + eb[3] / 2.0
            if (
                ocr_erase._normalize_for_match(cand["text"]) == ocr_erase._normalize_for_match(existing["text"])
                and abs(cx - ex) <= max(cb[2], eb[2]) * 0.35
                and abs(cy - ey) <= max(cb[3], eb[3]) * 0.5
            ):
                dup = True
                break
        if not dup:
            deduped_texts.append(cand)

    deduped_texts.sort(key=lambda it: (it["source_bbox"][1] // 16, it["source_bbox"][0]))
    review_cnt = sum(1 for t in deduped_texts if t.get("needs_review"))

    layout: dict[str, Any] = {
        "units": "fraction",
        "ref_width": ref_w,
        "ref_height": ref_h,
        "layers": visual_layers,
        "needs_review_count": review_cnt,
        "texts": deduped_texts,
    }
    layout_path = out_dir / "layout.json"
    layout_path.write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    guard_proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "layout_guard.py"), str(layer_paths[0]), str(layout_path), "--strict"],
        capture_output=True,
        text=True,
    )
    if guard_proc.returncode != 0:
        raise RuntimeError(f"layout_guard --strict failed:\n{guard_proc.stdout}\n{guard_proc.stderr}")

    pptx_path = out_dir / "figure.pptx"
    svg_path = out_dir / "figure.svg"
    if export_pptx:
        deck = compose_pptx._load_deck(layout_path)
        compose_pptx.build_pptx(deck, pptx_path)
    if export_svg:
        sdeck = compose_svg._load_deck(layout_path)
        svg_str = compose_svg.build_slide_svg(sdeck, sdeck["slides"][0], embed_images=True)
        svg_path.write_text(svg_str, encoding="utf-8")

    return {
        "ref_size": [ref_w, ref_h],
        "input_layers": len(layer_paths),
        "visual_layers_kept": len(visual_layers),
        "live_text_boxes": len(deduped_texts),
        "needs_review_count": review_cnt,
        "layout_path": str(layout_path),
        "pptx_path": str(pptx_path) if export_pptx else None,
        "svg_path": str(svg_path) if export_svg else None,
        "layer_reports": layer_reports,
    }


# ---------------------------------------------------------------------------
# SVG_LAYERING parser, FigureSpec text aligner & SVG -> Multi-Layer PPTX bridge
# ---------------------------------------------------------------------------

_TRANSFORM_TOKEN_RE = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")
_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_SUB_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ", "0123456789+-=()aehijklmnoprstuvx")
_SUP_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵀᴷⱽᴿᶜ", "0123456789+-=()TKVRC")


def _local_tag(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if "}" in el.tag else el.tag


def _parse_num(raw: Any, default: float = 0.0) -> float:
    if raw is None:
        return default
    m = _NUM_RE.search(str(raw))
    return float(m.group(0)) if m else default


def _parse_style_map(el: ET.Element) -> dict[str, str]:
    out: dict[str, str] = {}
    style_str = el.attrib.get("style", "")
    for chunk in style_str.split(";"):
        if ":" in chunk:
            k, v = chunk.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _apply_transform(tf_str: str, mat: tuple[float, float, float, float, float, float]) -> tuple[float, float, float, float, float, float]:
    """Multiply 2D affine matrix `(a, b, c, d, e, f)` by SVG transform attribute."""

    a, b, c, d, e, f = mat
    for fn, arg_str in _TRANSFORM_TOKEN_RE.findall(tf_str or ""):
        nums = [float(x) for x in _NUM_RE.findall(arg_str)]
        fn_l = fn.lower()
        if fn_l == "translate" and nums:
            tx = nums[0]
            ty = nums[1] if len(nums) > 1 else 0.0
            na, nb, nc, nd, ne, nf = 1.0, 0.0, 0.0, 1.0, tx, ty
        elif fn_l == "scale" and nums:
            sx = nums[0]
            sy = nums[1] if len(nums) > 1 else sx
            na, nb, nc, nd, ne, nf = sx, 0.0, 0.0, sy, 0.0, 0.0
        elif fn_l == "matrix" and len(nums) == 6:
            na, nb, nc, nd, ne, nf = nums
        else:
            continue
        a, b, c, d, e, f = (
            a * na + c * nb,
            b * na + d * nb,
            a * nc + c * nd,
            b * nc + d * nd,
            a * ne + c * nf + e,
            b * ne + d * nf + f,
        )
    return (a, b, c, d, e, f)


def _parse_svg_canvas_size(root: ET.Element) -> tuple[int, int]:
    vb = root.attrib.get("viewBox") or root.attrib.get("viewbox")
    if vb:
        nums = [float(x) for x in _NUM_RE.findall(vb)]
        if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
            return int(round(nums[2])), int(round(nums[3]))
    w = int(round(_parse_num(root.attrib.get("width"), 1376.0)))
    h = int(round(_parse_num(root.attrib.get("height"), 768.0)))
    return max(64, w), max(64, h)


def _estimate_text_width_px(text: str, font_px: float) -> float:
    width = 0.0
    for ch in text:
        if ord(ch) >= 0x2E80:
            width += font_px * 1.02
        elif ch.isupper():
            width += font_px * 0.66
        elif ch in "ilI.,:;|!' ":
            width += font_px * 0.30
        else:
            width += font_px * 0.56
    return max(font_px * 0.9, width)


def _split_unicode_script_runs(text: str) -> list[dict[str, Any]] | None:
    """Split Unicode subscript/superscript characters into native PPTX/SVG `runs` when present."""

    sub_chars = set("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
    sup_chars = set("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵀᴷⱽᴿᶜ")
    if not any((ch in sub_chars or ch in sup_chars) for ch in text):
        return None

    runs: list[dict[str, Any]] = []
    cur_mode = "normal"
    buf: list[str] = []

    def flush() -> None:
        if not buf:
            return
        raw_s = "".join(buf)
        if cur_mode == "sub":
            runs.append({"text": raw_s.translate(_SUB_MAP), "subscript": True})
        elif cur_mode == "sup":
            runs.append({"text": raw_s.translate(_SUP_MAP), "superscript": True})
        else:
            runs.append({"text": raw_s})
        buf.clear()

    for ch in text:
        mode = "sub" if ch in sub_chars else ("sup" if ch in sup_chars else "normal")
        if mode != cur_mode:
            flush()
            cur_mode = mode
        buf.append(ch)
    flush()
    return runs if len(runs) > 1 or any(r.get("subscript") or r.get("superscript") for r in runs) else None


def ingest_nb3_svg(
    svg_path: Path,
    out_svg_path: Path,
    *,
    spec_path: Path | None = None,
    out_pptx_path: Path | None = None,
    out_layout_path: Path | None = None,
    font: str = "Plus Jakarta Sans",
) -> dict[str, Any]:
    """Sanitize & FigureSpec-align a Nano Banana 3 `SVG_LAYERING` SVG, with optional multi-layer PPTX export."""

    raw_xml = svg_path.read_text(encoding="utf-8")
    tree = ET.ElementTree(ET.fromstring(raw_xml))
    root = tree.getroot()
    ref_w, ref_h = _parse_svg_canvas_size(root)
    root.set("width", str(ref_w))
    root.set("height", str(ref_h))
    if not (root.attrib.get("viewBox") or root.attrib.get("viewbox")):
        root.set("viewBox", f"0 0 {ref_w} {ref_h}")

    # Strip unsafe <script> elements if any
    for parent in list(root.iter()):
        for child in list(parent):
            if _local_tag(child).lower() == "script":
                parent.remove(child)

    # Walk SVG tree to collect <text> nodes with inherited transforms and styles
    text_records: list[dict[str, Any]] = []

    def walk(
        el: ET.Element,
        mat: tuple[float, float, float, float, float, float],
        inh_style: dict[str, str],
    ) -> None:
        cur_mat = _apply_transform(el.attrib.get("transform", ""), mat)
        cur_style = dict(inh_style)
        for attr in ("fill", "font-size", "font-weight", "font-style", "text-anchor", "font-family"):
            if attr in el.attrib:
                cur_style[attr] = el.attrib[attr]
        cur_style.update(_parse_style_map(el))

        tag = _local_tag(el)
        if tag == "text":
            full_parts: list[str] = []
            tspans = [ch for ch in list(el) if _local_tag(ch) == "tspan"]
            if tspans:
                line_strs: list[str] = []
                cur_line: list[str] = []
                if el.text and el.text.strip():
                    cur_line.append(el.text.strip())
                for idx_ts, ts in enumerate(tspans):
                    dy_val = _parse_num(ts.attrib.get("dy"), 0.0)
                    ts_txt = "".join(ts.itertext()).strip()
                    if not ts_txt:
                        continue
                    if idx_ts > 0 and dy_val > 2.0 and cur_line:
                        line_strs.append("".join(cur_line))
                        cur_line = [ts_txt]
                    else:
                        cur_line.append(ts_txt)
                if cur_line:
                    line_strs.append("".join(cur_line))
                joined = "\n".join(line_strs).strip()
            else:
                joined = "".join(el.itertext()).strip()

            if joined:
                lx = _parse_num(el.attrib.get("x"), 0.0)
                ly = _parse_num(el.attrib.get("y"), 0.0)
                if tspans and "x" not in el.attrib and "x" in tspans[0].attrib:
                    lx = _parse_num(tspans[0].attrib.get("x"), lx)
                if tspans and "y" not in el.attrib and "y" in tspans[0].attrib:
                    ly = _parse_num(tspans[0].attrib.get("y"), ly)

                a, b, c, d, e, f = cur_mat
                gx = a * lx + c * ly + e
                gy = b * lx + d * ly + f
                scale_y = math.hypot(b, d) or 1.0
                raw_fs = _parse_num(cur_style.get("font-size"), 18.0) * scale_y
                fs = max(8.0, raw_fs)

                anchor = cur_style.get("text-anchor", "start").strip().lower()
                fw_raw = cur_style.get("font-weight", "400").strip().lower()
                is_bold = fw_raw in {"bold", "bolder", "600", "700", "800", "900"}
                is_italic = cur_style.get("font-style", "normal").strip().lower() == "italic"
                fill_raw = cur_style.get("fill", "#1e2b58").strip()
                fill_hex = compose_svg._hex_color(fill_raw, default="#1e2b58")

                lines = joined.split("\n")
                est_w = max(_estimate_text_width_px(line, fs) for line in lines) + 8.0
                est_h = max(fs * 1.28 * len(lines), fs + 4.0)

                if anchor == "middle":
                    bx0 = gx - est_w / 2.0
                    align = "center"
                elif anchor == "end":
                    bx0 = gx - est_w
                    align = "right"
                else:
                    bx0 = gx
                    align = "left"
                # SVG <text y="..."> defaults to alphabetic baseline (~0.82 * fs below top)
                dom_base = (el.attrib.get("dominant-baseline") or cur_style.get("dominant-baseline") or "").lower()
                if dom_base in {"central", "middle"}:
                    by0 = gy - est_h / 2.0
                elif dom_base in {"hanging", "text-before-edge"}:
                    by0 = gy
                else:
                    by0 = gy - fs * 0.85

                px0 = int(max(0, min(ref_w - 4, round(bx0))))
                py0 = int(max(0, min(ref_h - 4, round(by0))))
                pw = int(max(4, min(ref_w - px0, round(est_w))))
                ph = int(max(6, min(ref_h - py0, round(est_h))))

                text_records.append(
                    {
                        "element": el,
                        "text": joined,
                        "confidence": 0.99,
                        "bbox": [px0, py0, pw, ph],
                        "size_px": int(round(fs)),
                        "bold": is_bold,
                        "italic": is_italic,
                        "color": fill_hex,
                        "align": align,
                    }
                )
            return

        for child in list(el):
            walk(child, cur_mat, cur_style)

    walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), {})

    spec_matched = 0
    if spec_path is not None and spec_path.is_file():
        spec_data = json.loads(spec_path.read_text(encoding="utf-8"))
        rc = spec_data.get("render_config") or {}
        if rc.get("named_font") and font == "Plus Jakarta Sans":
            font = str(rc["named_font"])
        spec_strings = ocr_erase.extract_spec_strings(spec_data)
        spec_matched = ocr_erase.align_boxes_with_spec(text_records, spec_strings)

    # Update live <text> nodes in the SVG with aligned strings & normalized font family
    installed = compose_pptx._installed_families()
    pptx_font = font
    if installed is not None and pptx_font.lower() not in installed:
        for fallback_f in ("Helvetica Neue", "Arial", "PingFang SC"):
            if fallback_f.lower() in installed:
                pptx_font = fallback_f
                break

    texts_layout: list[dict[str, Any]] = []
    needs_review_count = 0
    for idx_t, rec in enumerate(text_records, 1):
        el = rec["element"]
        aligned_txt = str(rec["text"])
        el.set("font-family", compose_svg._font_stack(font))
        if "\n" not in aligned_txt and not list(el):
            el.text = aligned_txt
        elif "\n" not in aligned_txt and len(list(el)) == 1 and _local_tag(list(el)[0]) == "tspan":
            list(el)[0].text = aligned_txt

        px0, py0, pw, ph = rec["bbox"]
        size_px = int(rec["size_px"])
        entry: dict[str, Any] = {
            "text": aligned_txt,
            "x": round(px0 / float(ref_w), 6),
            "y": round(py0 / float(ref_h), 6),
            "w": round(pw / float(ref_w), 6),
            "h": round(ph / float(ref_h), 6),
            "source_bbox": [px0, py0, pw, ph],
            "size_px": size_px,
            "color": rec["color"],
            "bold": rec["bold"],
            "italic": rec["italic"],
            "align": rec["align"],
            "valign": "middle",
            "font": pptx_font,
        }
        runs = _split_unicode_script_runs(aligned_txt)
        if runs:
            entry["runs"] = runs
        if min(size_px * 0.75, size_px * 540.0 / max(1, ref_h)) < 6.2:
            entry["small_text_ok"] = True
        reasons = ocr_erase.assess_box_review(rec)
        if reasons:
            entry["needs_review"] = True
            entry["review_reasons"] = reasons
            needs_review_count += 1
        texts_layout.append(entry)

    # Assign semantic IDs to top-level <g> groups if missing
    top_groups = [ch for ch in list(root) if _local_tag(ch) == "g"]
    for g_idx, g_el in enumerate(top_groups, 1):
        if "id" not in g_el.attrib:
            g_el.set("id", f"nb3-layer-{g_idx:02d}")

    out_svg_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_svg_path, encoding="utf-8", xml_declaration=True)

    result: dict[str, Any] = {
        "ref_size": [ref_w, ref_h],
        "svg_top_groups": len(top_groups),
        "text_elements": len(texts_layout),
        "spec_matched": spec_matched,
        "needs_review_count": needs_review_count,
        "out_svg": str(out_svg_path),
    }

    if out_pptx_path is not None or out_layout_path is not None:
        work_dir = (out_layout_path.parent if out_layout_path else out_pptx_path.parent)  # type: ignore[union-attr]
        work_dir.mkdir(parents=True, exist_ok=True)

        def _strip_texts_in_place(node: ET.Element) -> bool:
            """Remove all <text> descendants; return True if any non-text visual graphic remains."""
            has_visual = False
            for ch in list(node):
                ctag = _local_tag(ch)
                if ctag == "text":
                    node.remove(ch)
                elif ctag in {"defs", "metadata", "title", "desc"}:
                    continue
                elif ctag == "g":
                    if _strip_texts_in_place(ch):
                        has_visual = True
                    else:
                        node.remove(ch)
                else:
                    has_visual = True
            return has_visual

        defs_nodes = [copy.deepcopy(ch) for ch in list(root) if _local_tag(ch) == "defs"]
        layer_entries: list[dict[str, Any]] = []
        rasterizer_used = ""

        # Split top-level children into visual layers (preserving exact z-order!)
        non_defs_children = [ch for ch in list(root) if _local_tag(ch) not in {"defs", "metadata", "title", "desc"}]
        layer_seq = 0
        for child in non_defs_children:
            if _local_tag(child) == "text":
                continue
            sub_root = ET.Element(f"{{{SVG_NS}}}svg", {
                "width": str(ref_w),
                "height": str(ref_h),
                "viewBox": root.attrib.get("viewBox", f"0 0 {ref_w} {ref_h}"),
            })
            for dn in defs_nodes:
                sub_root.append(copy.deepcopy(dn))
            cloned_child = copy.deepcopy(child)
            if _local_tag(cloned_child) == "g":
                if not _strip_texts_in_place(cloned_child):
                    continue
                raw_lid = cloned_child.attrib.get("id") or f"svg_layer_{layer_seq:02d}"
            else:
                raw_lid = cloned_child.attrib.get("id") or f"{_local_tag(cloned_child)}_{layer_seq:02d}"

            sub_root.append(cloned_child)
            safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_lid).strip("_") or f"layer_{layer_seq:02d}"
            sub_svg_file = work_dir / f".nb3_vec_{layer_seq:02d}_{safe_stem}.svg"
            png_name = f"nb3_layer_{layer_seq:02d}_{safe_stem}.png"
            png_file = work_dir / png_name
            ET.ElementTree(sub_root).write(sub_svg_file, encoding="utf-8", xml_declaration=True)
            try:
                rasterizer_used = rasterize_svg_to_rgba_png(sub_svg_file, png_file, ref_w, ref_h)
            finally:
                sub_svg_file.unlink(missing_ok=True)

            layer_entries.append(
                {
                    "id": safe_stem,
                    "name": raw_lid,
                    "role": _infer_layer_role(safe_stem, layer_seq, len(non_defs_children), False),
                    "file": png_name,
                    "x": 0.0,
                    "y": 0.0,
                    "w": 1.0,
                    "h": 1.0,
                    "source_bbox": [0, 0, ref_w, ref_h],
                }
            )
            layer_seq += 1

        layout_dict: dict[str, Any] = {
            "units": "fraction",
            "ref_width": ref_w,
            "ref_height": ref_h,
            "layers": layer_entries,
            "needs_review_count": needs_review_count,
            "texts": texts_layout,
        }
        final_layout_path = out_layout_path or (work_dir / "layout.json")
        final_layout_path.write_text(json.dumps(layout_dict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        if layer_entries:
            ref_png_for_guard = work_dir / layer_entries[0]["file"]
            guard_proc = subprocess.run(
                [sys.executable, str(SCRIPTS_DIR / "layout_guard.py"), str(ref_png_for_guard), str(final_layout_path), "--strict"],
                capture_output=True,
                text=True,
            )
            if guard_proc.returncode != 0:
                raise RuntimeError(f"layout_guard --strict failed on SVG layers:\n{guard_proc.stdout}\n{guard_proc.stderr}")

        if out_pptx_path is not None:
            deck = compose_pptx._load_deck(final_layout_path)
            compose_pptx.build_pptx(deck, out_pptx_path)
            result["out_pptx"] = str(out_pptx_path)

        result["out_layout"] = str(final_layout_path)
        result["pptx_visual_layers"] = len(layer_entries)
        result["svg_rasterizer"] = rasterizer_used

    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_lay = sub.add_parser("ingest-layers", help="Convert NB3 2-6 RGBA layer PNGs into multi-layer PPTX + SVG")
    p_lay.add_argument("--layers", nargs="+", type=Path, help="Ordered back-to-front RGBA PNG layers")
    p_lay.add_argument("--layers-dir", type=Path, help="Directory of sorted layer_*.png files")
    p_lay.add_argument("--out-dir", required=True, type=Path, help="Output directory for layout.json, figure.pptx, figure.svg")
    p_lay.add_argument("--spec", type=Path, default=None, help="Optional FigureSpec@1 JSON for text alignment")
    p_lay.add_argument("--font", default="Helvetica Neue", help="Target installed font family")
    p_lay.add_argument("--ocr-backend", default="auto", choices=("auto", "vision", "rapidocr", "tesseract", "boxes-json"))
    p_lay.add_argument("--erase-engine", default="auto", choices=("auto", "python", "swift"))
    p_lay.add_argument("--boxes-map-json", type=Path, default=None, help="Optional precomputed {layer_name: [boxes]} JSON")
    p_lay.add_argument("--no-pptx", action="store_true")
    p_lay.add_argument("--no-svg", action="store_true")

    p_svg = sub.add_parser("ingest-svg", help="Sanitize & align NB3 SVG_LAYERING SVG and optionally export multi-layer PPTX")
    p_svg.add_argument("--svg", required=True, type=Path, help="Input Nano Banana 3 layered .svg")
    p_svg.add_argument("--out-svg", required=True, type=Path, help="Cleaned & FigureSpec-aligned .svg path")
    p_svg.add_argument("--spec", type=Path, default=None, help="Optional FigureSpec@1 JSON")
    p_svg.add_argument("--out-pptx", type=Path, default=None, help="Optional output multi-layer .pptx path")
    p_svg.add_argument("--out-layout", type=Path, default=None, help="Optional output layout.json path")
    p_svg.add_argument("--font", default="Plus Jakarta Sans", help="Preferred font family")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "ingest-layers":
            paths: list[Path] = []
            if args.layers:
                paths.extend(args.layers)
            elif args.layers_dir and args.layers_dir.is_dir():
                paths.extend(sorted(args.layers_dir.glob("*.png")))
            if not paths:
                raise ValueError("Provide --layers <png...> or --layers-dir <dir>")
            res = ingest_decomposed_layers(
                paths,
                args.out_dir,
                spec_path=args.spec,
                font=args.font,
                ocr_backend=args.ocr_backend,
                erase_engine=args.erase_engine,
                boxes_map_json=args.boxes_map_json,
                export_pptx=not args.no_pptx,
                export_svg=not args.no_svg,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "ingest-svg":
            res = ingest_nb3_svg(
                args.svg,
                args.out_svg,
                spec_path=args.spec,
                out_pptx_path=args.out_pptx,
                out_layout_path=args.out_layout,
                font=args.font,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
