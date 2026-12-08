#!/usr/bin/env python3
"""Quantitative hillclimb benchmark for Nano Banana 3 capabilities (baseline -> v1 -> v2).

Evaluates 16 end-to-end tasks (11 train + 5 held-out test) across all five Nano Banana 3
academic figure tracks by executing each variant's actual isolated `fig-draw` and `fig-pptx`
scripts in subprocesses and inspecting output pixels, alpha channels, OpenXML `.pptx` packages,
and `.svg` DOM trees:
  1. Spec, 14 Aspect Ratios & API-400 Preflight Guardrails (4 cases)
  2. Native RGBA Alpha Transparency & Text Erasure Preservation (3 cases)
  3. Decomposed 3-6 RGBA Layer Bundles -> Multi-Layer Editable PPTX & SVG (4 cases)
  4. Native `SVG_LAYERING` Ingestion, FigureSpec Alignment & SVG->PPTX Bridge (3 cases)
  5. Lossless Binary Mask Generation (`BASE_IMAGE` + `MASK`) & 8K Print DPI Planning (2 cases)
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FLOW = REPO_ROOT / ".claude" / "hillclimb" / "nano-banana-3"


# ---------------------------------------------------------------------------
# Pure-stdlib RGBA PNG generator & pixel/alpha inspector (zero Pillow needed)
# ---------------------------------------------------------------------------

def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def write_rgba_png(width: int, height: int, buf: bytearray, path: Path) -> Path:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(buf[y * stride : (y + 1) * stride])
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _png_chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png_rgba(path: Path) -> tuple[int, int, bytearray]:
    """Decode an 8-bit RGB, Grayscale, or RGBA PNG into a flat `W*H*4` RGBA bytearray."""

    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG file: {path}")
    pos = 8
    w = h = bd = ct = 0
    idats: list[bytes] = []
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos : pos + 4])[0]
        tag = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + ln]
        pos += 12 + ln
        if tag == b"IHDR":
            w, h, bd, ct, _, _, _ = struct.unpack(">IIBBBBB", chunk[:13])
        elif tag == b"IDAT":
            idats.append(chunk)
        elif tag == b"IEND":
            break
    if bd != 8 or ct not in (0, 2, 4, 6):
        raise ValueError(f"Unsupported PNG bit_depth={bd} color_type={ct}: {path}")
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[ct]
    raw = zlib.decompress(b"".join(idats))
    stride = w * bpp
    out = bytearray(w * h * 4)
    prev = bytearray(stride)
    off = 0
    for y in range(h):
        ft = raw[off]
        scan = bytearray(raw[off + 1 : off + 1 + stride])
        off += 1 + stride
        if ft == 1:
            for i in range(bpp, stride):
                scan[i] = (scan[i] + scan[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                left = scan[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                scan[i] = (scan[i] + _paeth(left, up, ul)) & 0xFF
        prev = scan
        row_out = y * w * 4
        if ct == 6:
            out[row_out : row_out + w * 4] = scan
        elif ct == 2:
            for x in range(w):
                out[row_out + x * 4 : row_out + x * 4 + 4] = bytes((scan[x * 3], scan[x * 3 + 1], scan[x * 3 + 2], 255))
        elif ct == 0:
            for x in range(w):
                v = scan[x]
                out[row_out + x * 4 : row_out + x * 4 + 4] = bytes((v, v, v, 255))
        elif ct == 4:
            for x in range(w):
                v, a = scan[x * 2], scan[x * 2 + 1]
                out[row_out + x * 4 : row_out + x * 4 + 4] = bytes((v, v, v, a))
    return w, h, out


def _fill_rect(buf: bytearray, w: int, h: int, x0: int, y0: int, rw: int, rh: int, rgba: tuple[int, int, int, int]) -> None:
    px = bytes(rgba)
    x1 = min(w, max(0, x0 + rw))
    y1 = min(h, max(0, y0 + rh))
    cx0 = max(0, x0)
    cy0 = max(0, y0)
    if x1 <= cx0 or y1 <= cy0:
        return
    span = px * (x1 - cx0)
    for y in range(cy0, y1):
        off = (y * w + cx0) * 4
        buf[off : off + (x1 - cx0) * 4] = span


def _paint_glyph_bars(buf: bytearray, w: int, h: int, bx: int, by: int, bw: int, bh: int, rgba: tuple[int, int, int, int]) -> None:
    """Paint crisp synthetic glyph strokes inside `[bx, by, bw, bh]` so erasure tests real pixels."""

    for gx in range(bx + 3, bx + bw - 3, 7):
        _fill_rect(buf, w, h, gx, by + 3, 3, max(4, bh - 6), rgba)
    _fill_rect(buf, w, h, bx + 3, by + bh // 2, max(4, bw - 6), 2, rgba)


def _base_spec(workspace: Path, *, aspect: str = "16:9", out_name: str = "out/fig.png") -> dict[str, Any]:
    return {
        "schema": "academic-figure/FigureSpec@1",
        "figure_id": "nb3_eval_fig",
        "plan_revision": "plan-1",
        "sources": [{"kind": "paper", "uri_or_path": "paper.md", "revision_or_page": "Fig 1", "evidence": "Method loop"}],
        "prompt": "Create a modern pastel airy architecture diagram showing Encoder feeding Policy Agent and Validator.",
        "aspect_ratio": aspect,
        "final_width_mm": 183,
        "visible_text": ["Encoder", "Policy Agent", "Validator", "Feedback xₜ₊₁"],
        "layout": {
            "composition": "pipeline",
            "hero": "policy",
            "reading_order": ["enc", "policy", "val"],
            "whitespace": "open",
        },
        "topology": {
            "components": [
                {"id": "enc", "label": "Encoder", "role": "input"},
                {"id": "policy", "label": "Policy Agent", "role": "decision"},
                {"id": "val", "label": "Validator", "role": "evaluator", "visible_text": ["Validator", "Feedback xₜ₊₁"]},
            ],
            "connections": [
                {"id": "e1", "from": "enc", "to": "policy", "kind": "executed", "direction": "forward"},
                {"id": "e2", "from": "policy", "to": "val", "kind": "executed", "direction": "forward"},
                {"id": "e3", "from": "val", "to": "policy", "kind": "feedback", "direction": "backward", "label": "Feedback xₜ₊₁"},
            ],
        },
        "style_profile": "pastel-airy-ui",
        "style_preset": "现代柔彩空气风",
        "style_source": "default",
        "style_selection": "waived",
        "style_grammar": {"marks": "rounded cards", "fills": "pastel tokens", "strokes": "1.2px", "typography": "sans", "shadow": "subtle"},
        "semantic_color_roles": {
            "agent": {"fill": "#DBE7FB", "outline": "#1E2B58", "title": "#0F172A"},
            "gate": {"fill": "#FAE8DC", "outline": "#A94417", "title": "#1E293B"},
        },
        "reference_images": [],
        "must_not_claim": ["autonomous wet lab"],
        "forbidden_connections": ["enc -> val"],
        "negative_constraints": ["no top banner", "no raw LaTeX"],
        "prompt_review": "waived",
        "workspace_root": str(workspace),
        "output_path": str(workspace / out_name),
    }


def _inspect_pptx_openxml(pptx_path: Path) -> dict[str, Any]:
    """Count `<p:pic>` picture layers and `<p:sp>` text boxes in slide1.xml."""

    if not pptx_path.is_file():
        return {"ok": False, "pics": 0, "textboxes": 0, "texts": []}
    with zipfile.ZipFile(pptx_path, "r") as zf:
        if "ppt/slides/slide1.xml" not in zf.namelist():
            return {"ok": False, "pics": 0, "textboxes": 0, "texts": []}
        xml_bytes = zf.read("ppt/slides/slide1.xml")
    root = ET.fromstring(xml_bytes)
    pics = 0
    textboxes = 0
    texts: list[str] = []
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "pic":
            pics += 1
        elif tag == "sp":
            t_parts = [t.text or "" for t in el.iter() if t.tag.rsplit("}", 1)[-1] == "t"]
            joined = "".join(t_parts).strip()
            if joined:
                textboxes += 1
                texts.append(joined)
    return {"ok": True, "pics": pics, "textboxes": textboxes, "texts": texts}


CASES: list[dict[str, Any]] = [
    # Track 1: Spec, 14 Aspect Ratios & API-400 Guardrails
    {"id": "nb3_spec_01_panoramic_4x1_banner", "split": "train", "tags": ["spec_and_api"], "prompt": "4:1 宽幅单行流水线 FigureSpec + NB3 render_config 编译与校验"},
    {"id": "nb3_spec_02_transparent_png_cutout", "split": "train", "tags": ["spec_and_api"], "prompt": "原生透明底 RGBA PNG FigureSpec 校验与 v1beta 编译"},
    {"id": "nb3_spec_03_api_trap_guardrails", "split": "train", "tags": ["spec_and_api"], "prompt": "拦截 NB3 四大 HTTP 400 陷阱（透明底+JPEG、v1 接口、WxH+比例冲突、SVG+PNG 后缀）"},
    {"id": "nb3_spec_04_tall_4x5_column_holdout", "split": "test", "tags": ["spec_and_api"], "prompt": "留出测试：4:5 单栏高图 + 命名字体与精确 HEX 锁定"},
    # Track 2: Native RGBA Alpha Transparency & Text Erasure
    {"id": "nb3_alpha_01_transparent_cutout_erase", "split": "train", "tags": ["rgba_transparency"], "prompt": "透明底学术卡片图抹字：100% 保持背景 Alpha=0 且卡片内部抹字干净"},
    {"id": "nb3_alpha_02_text_over_alpha_halo", "split": "train", "tags": ["rgba_transparency"], "prompt": "悬浮于纯透明 Alpha=0 通道上的连线标签抹除后必须恢复 (0,0,0,0) 零白块"},
    {"id": "nb3_alpha_03_dark_slide_overlay_holdout", "split": "test", "tags": ["rgba_transparency"], "prompt": "留出测试：深色幻灯片上的透明底架构图无白边合成 PPTX/SVG"},
    # Track 3: Multi-Layer 3-6 RGBA Decomposition -> Multi-Layer PPTX/SVG
    {"id": "nb3_layer_01_four_layer_separate_text", "split": "train", "tags": ["layer_decomposition"], "prompt": "NB3 四层拆解包（底色区+卡片+连线+独立文字层）合成 3 独立视觉层 + 真文本框 PPTX"},
    {"id": "nb3_layer_02_embedded_text_across_layers", "split": "train", "tags": ["layer_decomposition"], "prompt": "NB3 三层拆解包（前景卡片层自带标签）执行 Alpha 保真抹字并合成多图层 PPTX"},
    {"id": "nb3_layer_03_positioned_object_cutouts", "split": "train", "tags": ["layer_decomposition"], "prompt": "带局部坐标 {x,y,w,h,source_bbox} 的对象分割图层通过 layout_guard --strict 与多图层导出"},
    {"id": "nb3_layer_04_five_layer_agentic_holdout", "split": "test", "tags": ["layer_decomposition"], "prompt": "留出测试：5 层 AI4S 闭环拆图层包导出 4 视觉图层 PPTX + 分组 SVG"},
    # Track 4: Native SVG_LAYERING Ingestion, Alignment & SVG->PPTX
    {"id": "nb3_svg_01_layered_svg_spec_align", "split": "train", "tags": ["svg_layering"], "prompt": "NB3 SVG_LAYERING 矢量稿结合 FigureSpec 自动纠错、净化 <script> 并统一命名字体"},
    {"id": "nb3_svg_02_layered_svg_to_editable_pptx", "split": "train", "tags": ["svg_layering"], "prompt": "NB3 分层矢量 SVG 按 <g> 拆分为多张透明 RGBA 视觉层并转出真文本框可编辑 PPTX"},
    {"id": "nb3_svg_03_bilingual_math_svg_holdout", "split": "test", "tags": ["svg_layering"], "prompt": "留出测试：中英双语 + 数学上下标分层 SVG 拆分 runs 并转出多图层 PPTX"},
    # Track 5: Bounded Binary Mask & 8K Print DPI Pipeline
    {"id": "nb3_mask_01_audit_defect_lossless_mask", "split": "train", "tags": ["mask_and_8k"], "prompt": "从 RenderAudit 缺陷框与 layout.json 生成像素级等尺寸无损 PNG 二值编辑掩码"},
    {"id": "nb3_mask_02_8k_upscale_dpi_holdout", "split": "test", "tags": ["mask_and_8k"], "prompt": "留出测试：183mm 双栏图 2K 审图草稿 -> 8K (1066 DPI) 超分规划与成本优化校验"},
]


def _run_py(script: Path, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=45,
    )


def evaluate_case_on_skill(case: dict[str, Any], skill_root: Path, run_dir: Path) -> tuple[dict[str, float], dict[str, bool], dict[str, str]]:
    """Run one NB3 benchmark case against `skill_root` (`baseline`, `v1`, or `v2`)."""

    cid = case["id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    val_script = skill_root / "fig-draw" / "scripts" / "validate_figure_spec.py"
    nb_script = skill_root / "fig-draw" / "scripts" / "nano_banana.py"
    ocr_script = skill_root / "fig-pptx" / "scripts" / "ocr_erase.py"
    guard_script = skill_root / "fig-pptx" / "scripts" / "layout_guard.py"
    pptx_script = skill_root / "fig-pptx" / "scripts" / "compose_pptx.py"
    svg_script = skill_root / "fig-pptx" / "scripts" / "compose_svg.py"
    nb3_layers_script = skill_root / "fig-pptx" / "scripts" / "nb3_layers.py"

    spec_ok = False
    alpha_score = 1.0
    layer_score = 1.0
    text_score = 1.0
    deliv_ok = False
    notes: dict[str, str] = {}

    # ------------------------------------------------------------------
    # TRACK 1: Spec, 14 Aspect Ratios & API-400 Guardrails
    # ------------------------------------------------------------------
    if cid in {"nb3_spec_01_panoramic_4x1_banner", "nb3_spec_04_tall_4x5_column_holdout"}:
        ratio = "4:1" if "4x1" in cid else "4:5"
        spec = _base_spec(run_dir, aspect=ratio, out_name="out/banner.png")
        spec["final_width_mm"] = 183 if ratio == "4:1" else 85
        spec["render_config"] = {
            "model": "gemini-nano-banana-3",
            "api_version": "v1beta",
            "task": "generate",
            "background": "opaque",
            "image_size": "2K",
            "upscale_target": "8K" if ratio == "4:1" else "4K",
            "named_font": "Plus Jakarta Sans",
        }
        sp = run_dir / "spec.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        p_val = _run_py(val_script, ["--render-ready", "--workspace-root", str(run_dir), str(sp)], run_dir)
        spec_ok = p_val.returncode == 0
        notes["spec_and_guard_ok"] = "pass" if spec_ok else f"validate failed on aspect_ratio={ratio}: {p_val.stdout.strip()}"

        if nb_script.is_file() and spec_ok:
            out_req = run_dir / "req.json"
            p_nb = _run_py(nb_script, ["compile", str(sp), "--out", str(out_req)], run_dir)
            if p_nb.returncode == 0 and out_req.is_file():
                req = json.loads(out_req.read_text(encoding="utf-8"))
                has_v1beta = req.get("client_options", {}).get("http_options", {}).get("api_version") == "v1beta"
                has_font_hex = "Plus Jakarta Sans" in req.get("prompt", "") and "#DBE7FB" in req.get("prompt", "")
                deliv_ok = has_v1beta and has_font_hex and req.get("image_config", {}).get("aspect_ratio") == ratio
                text_score = 1.0 if has_font_hex else 0.0
                notes["deliverable_ok"] = "pass" if deliv_ok else "compiled request missing v1beta or font/HEX controls"
            else:
                text_score = 0.0
                notes["deliverable_ok"] = f"nano_banana.py compile failed: {p_nb.stderr.strip()}"
        else:
            text_score = 0.0
            layer_score = 0.0
            notes["deliverable_ok"] = "nano_banana.py missing or spec rejected"

    elif cid == "nb3_spec_02_transparent_png_cutout":
        spec = _base_spec(run_dir, aspect="16:9", out_name="out/cutout.png")
        spec["render_config"] = {
            "model": "gemini-nano-banana-3",
            "api_version": "v1beta",
            "task": "generate",
            "background": "transparent",
            "image_size": "2K",
            "named_font": "Nunito",
        }
        sp = run_dir / "spec.json"
        sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        p_val = _run_py(val_script, ["--render-ready", "--workspace-root", str(run_dir), str(sp)], run_dir)
        if p_val.returncode == 0 and nb_script.is_file():
            out_req = run_dir / "req.json"
            p_nb = _run_py(nb_script, ["compile", str(sp), "--out", str(out_req)], run_dir)
            if p_nb.returncode == 0 and out_req.is_file():
                req = json.loads(out_req.read_text(encoding="utf-8"))
                spec_ok = True
                deliv_ok = (
                    req.get("image_config", {}).get("background") == "TRANSPARENT"
                    and req.get("mime_type") == "image/png"
                    and "transparent RGBA" in req.get("prompt", "")
                )
                alpha_score = 1.0 if deliv_ok else 0.0
                notes["spec_and_guard_ok"] = "pass"
                notes["deliverable_ok"] = "pass" if deliv_ok else "transparent PNG config incomplete"
            else:
                alpha_score = 0.0
                notes["deliverable_ok"] = p_nb.stderr.strip()
        else:
            spec_ok = False
            alpha_score = 0.0
            notes["spec_and_guard_ok"] = "nano_banana.py missing or spec rejected"
            notes["deliverable_ok"] = "missing NB3 transparent request compiler"

    elif cid == "nb3_spec_03_api_trap_guardrails":
        # Verify validator actively catches ALL 4 HTTP 400 traps!
        traps_caught = 0
        # Trap 1: transparent + .jpg
        s1 = _base_spec(run_dir, out_name="out/bad.jpg")
        s1["render_config"] = {"background": "transparent", "api_version": "v1beta"}
        # Trap 2: api_version=v1 with transparent
        s2 = _base_spec(run_dir, out_name="out/bad.png")
        s2["render_config"] = {"background": "transparent", "api_version": "v1"}
        # Trap 3: custom pixel WxH combined with 16:9 aspect_ratio
        s3 = _base_spec(run_dir, aspect="16:9", out_name="out/bad2.png")
        s3["render_config"] = {"image_size": "2048x1024", "api_version": "v1beta"}
        # Trap 4: task=svg_layering with .png output
        s4 = _base_spec(run_dir, out_name="out/not_svg.png")
        s4["render_config"] = {"task": "svg_layering", "api_version": "v1beta"}

        for idx_t, bad_s in enumerate((s1, s2, s3, s4), 1):
            p_bad = run_dir / f"trap_{idx_t}.json"
            p_bad.write_text(json.dumps(bad_s), encoding="utf-8")
            res_t = _run_py(val_script, [str(p_bad)], run_dir)
            if res_t.returncode != 0:
                traps_caught += 1
        spec_ok = traps_caught == 4
        deliv_ok = spec_ok
        layer_score = traps_caught / 4.0
        notes["spec_and_guard_ok"] = "pass" if spec_ok else f"caught only {traps_caught}/4 NB3 API-400 traps"
        notes["deliverable_ok"] = notes["spec_and_guard_ok"]

    # ------------------------------------------------------------------
    # TRACK 2: Native RGBA Alpha Transparency & Text Erasure
    # ------------------------------------------------------------------
    elif cid in {"nb3_alpha_01_transparent_cutout_erase", "nb3_alpha_02_text_over_alpha_halo", "nb3_alpha_03_dark_slide_overlay_holdout"}:
        W, H = 640, 360
        buf = bytearray(W * H * 4)  # 100% transparent (0,0,0,0) canvas!
        # Two pastel cards on transparent canvas
        _fill_rect(buf, W, H, 40, 80, 220, 160, (219, 231, 251, 255))
        _fill_rect(buf, W, H, 380, 80, 220, 160, (250, 232, 220, 255))
        # Connector bridge
        _fill_rect(buf, W, H, 260, 158, 120, 4, (30, 43, 88, 255))

        boxes = [
            {"text": "Policy Agent", "confidence": 0.96, "bbox": [75, 130, 150, 28]},
            {"text": "Validator", "confidence": 0.97, "bbox": [425, 130, 130, 28]},
        ]
        _paint_glyph_bars(buf, W, H, 75, 130, 150, 28, (15, 23, 42, 255))
        _paint_glyph_bars(buf, W, H, 425, 130, 130, 28, (30, 41, 59, 255))

        if cid != "nb3_alpha_01_transparent_cutout_erase":
            # Add floating edge label directly over PURE TRANSPARENT (alpha=0) canvas!
            boxes.append({"text": "Feedback xₜ₊₁", "confidence": 0.94, "bbox": [265, 112, 110, 26]})
            _paint_glyph_bars(buf, W, H, 265, 112, 110, 26, (126, 87, 194, 255))

        src_png = write_rgba_png(W, H, buf, run_dir / "source_rgba.png")
        boxes_json = run_dir / "boxes.json"
        boxes_json.write_text(json.dumps({"boxes": boxes}, ensure_ascii=False), encoding="utf-8")
        spec = _base_spec(run_dir)
        spec_p = run_dir / "spec.json"
        spec_p.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")

        clean_png = run_dir / "clean_rgba.png"
        layout_json = run_dir / "layout.json"
        p_ocr = _run_py(
            ocr_script,
            [
                "--source", str(src_png),
                "--out-clean", str(clean_png),
                "--out-layout", str(layout_json),
                "--backend", "boxes-json",
                "--boxes-json", str(boxes_json),
                "--spec", str(spec_p),
                "--font", "Helvetica Neue",
            ],
            run_dir,
        )
        spec_ok = p_ocr.returncode == 0 and clean_png.is_file()
        if spec_ok:
            cw, ch, cbuf = read_png_rgba(clean_png)
            # Check background alpha preservation at 4 outer corners AND inside erased transparent floating box!
            corner_alphas = [cbuf[(y * cw + x) * 4 + 3] for x, y in ((10, 10), (620, 10), (10, 340), (620, 340))]
            floating_alpha_ok = True
            if len(boxes) == 3:
                # Sample center of erased floating label (265..375, 112..138) -> must be alpha == 0!
                sample_alphas = [
                    cbuf[(y * cw + x) * 4 + 3]
                    for y in range(115, 135, 4)
                    for x in range(270, 370, 10)
                ]
                floating_alpha_ok = max(sample_alphas) == 0

            bg_transparent_ratio = sum(1 for a in corner_alphas if a == 0) / 4.0
            alpha_score = round(bg_transparent_ratio * (1.0 if floating_alpha_ok else 0.25), 4)

            if cid == "nb3_alpha_03_dark_slide_overlay_holdout":
                # Composite clean_rgba.png as a foreground layer over a dark slide background in PPTX & SVG!
                dark_buf = bytearray(W * H * 4)
                _fill_rect(dark_buf, W, H, 0, 0, W, H, (15, 23, 42, 255))
                write_rgba_png(W, H, dark_buf, run_dir / "dark_bg.png")
                ld = json.loads(layout_json.read_text(encoding="utf-8"))
                ld["background"] = "dark_bg.png"
                ld["layers"] = [{"id": "cutout", "name": "Transparent Cutout", "file": "clean_rgba.png"}]
                layout_json.write_text(json.dumps(ld, indent=2, ensure_ascii=False), encoding="utf-8")

            p_guard = _run_py(guard_script, [str(src_png), str(layout_json), "--strict"], run_dir)
            pptx_out = run_dir / "out.pptx"
            svg_out = run_dir / "out.svg"
            p_px = _run_py(pptx_script, [str(layout_json), str(pptx_out)], run_dir)
            p_sv = _run_py(svg_script, [str(layout_json), str(svg_out)], run_dir)
            info = _inspect_pptx_openxml(pptx_out)
            exp_pics = 2 if cid == "nb3_alpha_03_dark_slide_overlay_holdout" else 1
            layer_score = 1.0 if info["pics"] == exp_pics else 0.0
            deliv_ok = (
                p_guard.returncode == 0
                and p_px.returncode == 0
                and p_sv.returncode == 0
                and alpha_score == 1.0
                and info["pics"] == exp_pics
                and info["textboxes"] == len(boxes)
            )
            notes["alpha_preserve"] = "pass" if alpha_score == 1.0 else f"RGBA alpha destroyed (corner_alphas={corner_alphas}, floating_alpha_ok={floating_alpha_ok})"
            notes["layer_fidelity"] = "pass" if layer_score == 1.0 else f"expected {exp_pics} PPTX picture layers, got {info['pics']}"
            notes["deliverable_ok"] = "pass" if deliv_ok else "alpha or multi-layer deliverable check failed"
        else:
            alpha_score = 0.0
            notes["spec_and_guard_ok"] = f"ocr_erase failed: {p_ocr.stderr.strip()}"

    # ------------------------------------------------------------------
    # TRACK 3: Multi-Layer Decomposed RGBA Bundles -> PPTX & SVG
    # ------------------------------------------------------------------
    elif cid in {
        "nb3_layer_01_four_layer_separate_text",
        "nb3_layer_02_embedded_text_across_layers",
        "nb3_layer_03_positioned_object_cutouts",
        "nb3_layer_04_five_layer_agentic_holdout",
    }:
        W, H = 640, 360
        if cid == "nb3_layer_03_positioned_object_cutouts":
            bg_buf = bytearray(W * H * 4)
            _fill_rect(bg_buf, W, H, 0, 0, W, H, (248, 250, 252, 255))
            src_bg = write_rgba_png(W, H, bg_buf, run_dir / "bg.png")

            card1 = bytearray(180 * 120 * 4)
            _fill_rect(card1, 180, 120, 0, 0, 180, 120, (219, 231, 251, 255))
            write_rgba_png(180, 120, card1, run_dir / "cutout_policy.png")

            card2 = bytearray(180 * 120 * 4)
            _fill_rect(card2, 180, 120, 0, 0, 180, 120, (250, 232, 220, 255))
            write_rgba_png(180, 120, card2, run_dir / "cutout_val.png")

            layout = {
                "units": "fraction",
                "ref_width": W,
                "ref_height": H,
                "background": "bg.png",
                "layers": [
                    {
                        "id": "policy_card",
                        "name": "Policy Cutout",
                        "file": "cutout_policy.png",
                        "x": round(60 / W, 6),
                        "y": round(110 / H, 6),
                        "w": round(180 / W, 6),
                        "h": round(120 / H, 6),
                        "source_bbox": [60, 110, 180, 120],
                    },
                    {
                        "id": "val_card",
                        "name": "Validator Cutout",
                        "file": "cutout_val.png",
                        "x": round(380 / W, 6),
                        "y": round(110 / H, 6),
                        "w": round(180 / W, 6),
                        "h": round(120 / H, 6),
                        "source_bbox": [380, 110, 180, 120],
                    },
                ],
                "texts": [
                    {
                        "text": "Policy Agent",
                        "x": round(80 / W, 6),
                        "y": round(155 / H, 6),
                        "w": round(140 / W, 6),
                        "h": round(28 / H, 6),
                        "source_bbox": [80, 155, 140, 28],
                        "size_px": 20,
                        "color": "#0f172a",
                        "bold": True,
                        "align": "center",
                        "valign": "middle",
                        "font": "Helvetica Neue",
                    }
                ],
            }
            lp = run_dir / "layout.json"
            lp.write_text(json.dumps(layout, indent=2), encoding="utf-8")
            pg = _run_py(guard_script, [str(src_bg), str(lp), "--strict"], run_dir)
            pp = _run_py(pptx_script, [str(lp), str(run_dir / "out.pptx")], run_dir)
            ps = _run_py(svg_script, [str(lp), str(run_dir / "out.svg")], run_dir)
            info = _inspect_pptx_openxml(run_dir / "out.pptx")
            spec_ok = pg.returncode == 0
            layer_score = round(min(1.0, info["pics"] / 3.0), 4) if info["pics"] == 3 else 0.0
            deliv_ok = spec_ok and pp.returncode == 0 and ps.returncode == 0 and info["pics"] == 3 and "group-policy_card" in (run_dir / "out.svg").read_text(encoding="utf-8") if (run_dir / "out.svg").is_file() else False
            notes["layer_fidelity"] = "pass" if info["pics"] == 3 else f"expected 3 positioned picture layers in PPTX, got {info['pics']}"
            notes["deliverable_ok"] = "pass" if deliv_ok else "positioned layers[] dropped or rejected"
        else:
            if not nb3_layers_script.is_file():
                spec_ok = False
                layer_score = 0.0
                alpha_score = 0.0
                text_score = 0.0
                deliv_ok = False
                notes["spec_and_guard_ok"] = "nb3_layers.py not implemented in this variant"
                notes["layer_fidelity"] = "0 multi-layer ingestion support"
            else:
                layers_in = run_dir / "raw_layers"
                layers_in.mkdir(parents=True, exist_ok=True)
                # Layer 0: background + zones
                l0 = bytearray(W * H * 4)
                _fill_rect(l0, W, H, 0, 0, W, H, (255, 255, 255, 255))
                _fill_rect(l0, W, H, 24, 30, 280, 300, (227, 242, 253, 255))
                _fill_rect(l0, W, H, 336, 30, 280, 300, (255, 244, 224, 255))
                p0 = write_rgba_png(W, H, l0, layers_in / "00_bg_zones.png")

                # Layer 1: cards (transparent outside cards!)
                l1 = bytearray(W * H * 4)
                _fill_rect(l1, W, H, 54, 120, 220, 110, (255, 255, 255, 255))
                _fill_rect(l1, W, H, 366, 120, 220, 110, (255, 255, 255, 255))

                # Layer 2: connectors
                l2 = bytearray(W * H * 4)
                _fill_rect(l2, W, H, 274, 172, 92, 5, (30, 43, 88, 255))

                boxes_map: dict[str, Any] = {}
                layer_files: list[Path] = [p0]

                if cid == "nb3_layer_02_embedded_text_across_layers":
                    # Text is embedded directly on l1 (cards + floating inter-card label!)
                    _paint_glyph_bars(l1, W, H, 84, 158, 150, 26, (30, 43, 88, 255))
                    _paint_glyph_bars(l1, W, H, 400, 158, 140, 26, (30, 43, 88, 255))
                    _paint_glyph_bars(l1, W, H, 276, 134, 88, 24, (126, 87, 194, 255))
                    p1 = write_rgba_png(W, H, l1, layers_in / "01_foreground_cards.png")
                    p2 = write_rgba_png(W, H, l2, layers_in / "02_connectors.png")
                    layer_files.extend([p1, p2])
                    boxes_map["01_foreground_cards.png"] = [
                        {"text": "Policy Agent", "confidence": 0.96, "bbox": [84, 158, 150, 26]},
                        {"text": "Validator", "confidence": 0.95, "bbox": [400, 158, 140, 26]},
                        {"text": "Feedback xt+1", "confidence": 0.89, "bbox": [276, 134, 88, 24]},
                    ]
                    exp_visual_layers = 3
                    exp_texts = 3
                else:
                    p1 = write_rgba_png(W, H, l1, layers_in / "01_module_cards.png")
                    p2 = write_rgba_png(W, H, l2, layers_in / "02_connectors.png")
                    layer_files.extend([p1, p2])
                    if cid == "nb3_layer_04_five_layer_agentic_holdout":
                        l2b = bytearray(W * H * 4)
                        _fill_rect(l2b, W, H, 70, 250, 80, 40, (219, 243, 254, 255))
                        p2b = write_rgba_png(W, H, l2b, layers_in / "03_badges.png")
                        layer_files.append(p2b)
                        exp_visual_layers = 4
                    else:
                        exp_visual_layers = 3

                    # Dedicated isolated typography RGBA layer!
                    lt = bytearray(W * H * 4)
                    _paint_glyph_bars(lt, W, H, 84, 158, 150, 26, (30, 43, 88, 255))
                    _paint_glyph_bars(lt, W, H, 400, 158, 140, 26, (30, 43, 88, 255))
                    _paint_glyph_bars(lt, W, H, 276, 134, 88, 24, (126, 87, 194, 255))
                    pt = write_rgba_png(W, H, lt, layers_in / "04_typography_alpha.png")
                    layer_files.append(pt)
                    boxes_map["04_typography_alpha.png"] = [
                        {"text": "Policy Agent", "confidence": 0.96, "bbox": [84, 158, 150, 26]},
                        {"text": "Validator", "confidence": 0.95, "bbox": [400, 158, 140, 26]},
                        {"text": "Feedback xt+1", "confidence": 0.88, "bbox": [276, 134, 88, 24]},
                    ]
                    exp_texts = 3

                bmap_p = run_dir / "boxes_map.json"
                bmap_p.write_text(json.dumps(boxes_map), encoding="utf-8")
                sp = run_dir / "spec.json"
                sp.write_text(json.dumps(_base_spec(run_dir), ensure_ascii=False), encoding="utf-8")
                out_bundle = run_dir / "out_bundle"
                p_ing = _run_py(
                    nb3_layers_script,
                    [
                        "ingest-layers",
                        "--layers", *[str(x) for x in layer_files],
                        "--out-dir", str(out_bundle),
                        "--spec", str(sp),
                        "--boxes-map-json", str(bmap_p),
                        "--font", "Helvetica Neue",
                    ],
                    run_dir,
                )
                spec_ok = p_ing.returncode == 0
                if spec_ok:
                    info = _inspect_pptx_openxml(out_bundle / "figure.pptx")
                    layer_score = 1.0 if info["pics"] == exp_visual_layers else 0.0
                    aligned_hit = "Feedback xₜ₊₁" in info["texts"]
                    text_score = 1.0 if (info["textboxes"] == exp_texts and aligned_hit) else 0.5
                    # Verify transparent alpha preserved on foreground layer 1
                    clean_l1 = next(out_bundle.glob("layer_01_*.png"), None)
                    if clean_l1:
                        _, _, l1_rgba = read_png_rgba(clean_l1)
                        alpha_score = 1.0 if l1_rgba[(10 * W + 10) * 4 + 3] == 0 else 0.0
                    deliv_ok = layer_score == 1.0 and text_score == 1.0 and alpha_score == 1.0 and (out_bundle / "figure.svg").is_file()
                    notes["layer_fidelity"] = "pass" if layer_score == 1.0 else f"expected {exp_visual_layers} layers, got {info['pics']}"
                    notes["text_align_acc"] = "pass" if text_score == 1.0 else f"texts={info['texts']}"
                    notes["deliverable_ok"] = "pass" if deliv_ok else "bundle export incomplete"
                else:
                    layer_score = 0.0
                    text_score = 0.0
                    notes["spec_and_guard_ok"] = f"nb3_layers ingest-layers failed: {p_ing.stderr.strip()}"

    # ------------------------------------------------------------------
    # TRACK 4: Native SVG_LAYERING Ingestion, Alignment & SVG->PPTX
    # ------------------------------------------------------------------
    elif cid in {
        "nb3_svg_01_layered_svg_spec_align",
        "nb3_svg_02_layered_svg_to_editable_pptx",
        "nb3_svg_03_bilingual_math_svg_holdout",
    }:
        if not nb3_layers_script.is_file():
            spec_ok = False
            layer_score = 0.0
            text_score = 0.0
            deliv_ok = False
            notes["spec_and_guard_ok"] = "nb3_layers.py missing in this variant"
        else:
            spec = _base_spec(run_dir)
            if cid == "nb3_svg_03_bilingual_math_svg_holdout":
                spec["visible_text"] = ["气味编码器", "动态引导策略", "评估门禁 pΔ(x*) < τ?", "反馈回路 xₜ₊₁"]
                raw_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">
  <script>alert(1)</script>
  <g id="zones"><rect x="20" y="20" width="760" height="410" rx="18" fill="#E3F2FD" stroke="#1E2B58" stroke-width="2"/></g>
  <g id="cards" transform="translate(40, 80)">
    <rect x="0" y="0" width="200" height="100" rx="12" fill="#FFFFFF" stroke="#1E2B58"/>
    <rect x="280" y="0" width="220" height="100" rx="12" fill="#FAE8DC" stroke="#1E2B58"/>
    <text x="100" y="55" font-size="22" font-weight="700" text-anchor="middle" fill="#1E2B58">气味编码器</text>
    <text x="390" y="55" font-size="20" text-anchor="middle" fill="#1E2B58">评估门禁 pΔ(x*) &lt; τ?</text>
  </g>
  <g id="arrows"><line x1="240" y1="130" x2="320" y2="130" stroke="#1E2B58" stroke-width="3"/>
    <text x="280" y="115" font-size="16" text-anchor="middle" fill="#7E57C2">反馈回路 xt+1</text>
  </g>
</svg>"""
            else:
                raw_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 450">
  <script>console.log('strip')</script>
  <g id="layer_zones"><rect x="20" y="30" width="760" height="390" rx="16" fill="#EDF4FB" stroke="#1E2B58" stroke-width="2"/></g>
  <g id="layer_cards" transform="translate(50, 120)">
    <rect x="0" y="0" width="190" height="110" rx="10" fill="#FFFFFF" stroke="#1E2B58"/>
    <rect x="270" y="0" width="200" height="110" rx="10" fill="#DBE7FB" stroke="#1E2B58"/>
    <rect x="530" y="0" width="170" height="110" rx="10" fill="#FAE8DC" stroke="#1E2B58"/>
    <text x="95" y="60" font-size="22" font-weight="bold" text-anchor="middle" fill="#1E2B58">Encoder</text>
    <text x="370" y="60" font-size="22" font-weight="bold" text-anchor="middle" fill="#0F172A">Polcy Agent</text>
    <text x="615" y="60" font-size="22" font-weight="bold" text-anchor="middle" fill="#1E293B">Validator</text>
  </g>
  <g id="layer_connectors">
    <path d="M 240 175 L 320 175" stroke="#1E2B58" stroke-width="3"/>
    <path d="M 520 175 L 580 175" stroke="#1E2B58" stroke-width="3"/>
    <text x="450" y="290" font-size="18" text-anchor="middle" fill="#7E57C2">Feedback xt+1</text>
  </g>
</svg>"""

            in_svg = run_dir / "raw_nb3.svg"
            in_svg.write_text(raw_svg, encoding="utf-8")
            sp = run_dir / "spec.json"
            sp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
            clean_svg = run_dir / "clean.svg"
            out_pptx = run_dir / "from_svg.pptx"
            out_layout = run_dir / "svg_layout.json"

            cmd = ["ingest-svg", "--svg", str(in_svg), "--out-svg", str(clean_svg), "--spec", str(sp), "--font", "Helvetica Neue"]
            if cid != "nb3_svg_01_layered_svg_spec_align":
                cmd.extend(["--out-pptx", str(out_pptx), "--out-layout", str(out_layout)])

            p_svg = _run_py(nb3_layers_script, cmd, run_dir)
            spec_ok = p_svg.returncode == 0 and clean_svg.is_file()
            if spec_ok:
                cleaned_txt = clean_svg.read_text(encoding="utf-8")
                no_script = "<script" not in cleaned_txt.lower()
                if cid == "nb3_svg_01_layered_svg_spec_align":
                    aligned_ok = "Policy Agent" in cleaned_txt and "Feedback xₜ₊₁" in cleaned_txt
                    text_score = 1.0 if aligned_ok else 0.0
                    deliv_ok = no_script and aligned_ok
                else:
                    info = _inspect_pptx_openxml(out_pptx)
                    layer_score = 1.0 if info["pics"] == 3 else 0.0
                    if cid == "nb3_svg_03_bilingual_math_svg_holdout":
                        ld = json.loads(out_layout.read_text(encoding="utf-8"))
                        has_runs = any(t.get("runs") for t in ld.get("texts", []))
                        text_score = 1.0 if (info["textboxes"] == 3 and has_runs) else 0.0
                    else:
                        text_score = 1.0 if (info["textboxes"] == 4 and "Policy Agent" in info["texts"]) else 0.0
                    deliv_ok = no_script and layer_score == 1.0 and text_score == 1.0
                notes["layer_fidelity"] = "pass" if layer_score == 1.0 else "SVG <g> layer decomposition mismatch"
                notes["text_align_acc"] = "pass" if text_score == 1.0 else "SVG <text> FigureSpec alignment/runs mismatch"
                notes["deliverable_ok"] = "pass" if deliv_ok else "SVG ingestion deliverable incomplete"
            else:
                layer_score = 0.0
                text_score = 0.0
                notes["spec_and_guard_ok"] = f"ingest-svg failed: {p_svg.stderr.strip()}"

    # ------------------------------------------------------------------
    # TRACK 5: Bounded Lossless Binary Mask & 8K Print DPI Pipeline
    # ------------------------------------------------------------------
    elif cid == "nb3_mask_01_audit_defect_lossless_mask":
        if not nb_script.is_file():
            spec_ok = False
            deliv_ok = False
            layer_score = 0.0
            notes["spec_and_guard_ok"] = "nano_banana.py missing in this variant"
        else:
            W, H = 800, 450
            base_buf = bytearray(W * H * 4)
            _fill_rect(base_buf, W, H, 0, 0, W, H, (255, 255, 255, 255))
            base_png = write_rgba_png(W, H, base_buf, run_dir / "base_r0.png")
            audit = {"defects": [{"id": "d1", "status": "fail", "bbox": [200, 100, 160, 90]}]}
            audit_p = run_dir / "audit.json"
            audit_p.write_text(json.dumps(audit), encoding="utf-8")
            mask_png = run_dir / "repair_mask.png"

            p_m = _run_py(
                nb_script,
                ["mask", "--base-image", str(base_png), "--from-audit", str(audit_p), "--pad", "4", "--out", str(mask_png)],
                run_dir,
            )
            spec = _base_spec(run_dir, out_name="out/repaired.png")
            spec["reference_images"] = [str(base_png)]
            spec["render_config"] = {
                "model": "gemini-nano-banana-3",
                "api_version": "v1beta",
                "task": "masked_edit",
                "mask_path": str(mask_png),
            }
            sp = run_dir / "masked_spec.json"
            sp.write_text(json.dumps(spec), encoding="utf-8")
            p_v = _run_py(val_script, ["--render-ready", "--workspace-root", str(run_dir), str(sp)], run_dir)
            p_c = _run_py(
                nb_script,
                ["compile", str(sp), "--mode", "masked_edit", "--base-image", str(base_png), "--mask-image", str(mask_png), "--out", str(run_dir / "mreq.json")],
                run_dir,
            )
            spec_ok = p_m.returncode == 0 and p_v.returncode == 0 and p_c.returncode == 0
            if spec_ok and mask_png.is_file():
                mw, mh, mbuf = read_png_rgba(mask_png)
                inside_white = mbuf[(140 * mw + 260) * 4] == 255
                outside_black = mbuf[(20 * mw + 20) * 4] == 0
                deliv_ok = (mw, mh) == (W, H) and inside_white and outside_black
                notes["deliverable_ok"] = "pass" if deliv_ok else "mask pixels/dimensions invalid"
            else:
                notes["spec_and_guard_ok"] = f"mask pipeline failed: {p_m.stderr} {p_v.stdout} {p_c.stderr}"

    elif cid == "nb3_mask_02_8k_upscale_dpi_holdout":
        if not nb_script.is_file():
            spec_ok = False
            deliv_ok = False
            notes["spec_and_guard_ok"] = "nano_banana.py missing in this variant"
        else:
            p_dpi = _run_py(nb_script, ["plan-dpi", "--width-mm", "183", "--aspect-ratio", "16:9", "--target-dpi", "600"], run_dir)
            spec_ok = p_dpi.returncode == 0
            if spec_ok:
                plan = json.loads(p_dpi.stdout)
                dpi_8k = float(plan["tiers"]["8K"]["effective_dpi"])
                rec_up = plan["recommended_upscale_target"]
                savings = float(plan["cost_comparison_3_rounds_usd"]["savings_pct"])
                deliv_ok = dpi_8k >= 1000.0 and rec_up == "8K" and savings >= 50.0
                notes["deliverable_ok"] = "pass" if deliv_ok else f"unexpected DPI plan: {plan}"
            else:
                notes["spec_and_guard_ok"] = p_dpi.stderr.strip()

    overall = (
        1.0
        if (spec_ok and deliv_ok and alpha_score >= 0.99 and layer_score >= 0.99 and text_score >= 0.99)
        else 0.0
    )
    grade = {
        "overall_pass": overall,
        "spec_and_guard_ok": 1.0 if spec_ok else 0.0,
        "alpha_preserve": alpha_score,
        "layer_fidelity": layer_score,
        "text_align_acc": text_score,
        "deliverable_ok": 1.0 if deliv_ok else 0.0,
    }
    checks = {
        "spec_and_guard_ok": spec_ok,
        "alpha_preserve": alpha_score >= 0.99,
        "layer_fidelity": layer_score >= 0.99,
        "text_align_acc": text_score >= 0.99,
        "deliverable_ok": deliv_ok,
    }
    explanation = {
        k: notes.get(k, "pass" if checks[k] else "failed")
        for k in ("spec_and_guard_ok", "alpha_preserve", "layer_fidelity", "text_align_acc", "deliverable_ok")
    }
    return grade, checks, explanation


def _init_flow_state(flow_dir: Path) -> None:
    flow_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "name": "nano-banana-3",
        "created_at": "2026-12-09T05:00:00Z",
        "metrics": [
            {"id": "overall_pass", "label": "端到端总通过率", "kind": "binary", "better": "higher"},
            {"id": "spec_and_guard_ok", "label": "规格与 400 防呆门禁", "kind": "binary", "better": "higher"},
            {"id": "alpha_preserve", "label": "透明底 Alpha 保真", "kind": "continuous", "better": "higher"},
            {"id": "layer_fidelity", "label": "多图层结构完整率", "kind": "continuous", "better": "higher"},
            {"id": "text_align_acc", "label": "文本对齐准确率", "kind": "continuous", "better": "higher"},
            {"id": "deliverable_ok", "label": "成品导出通过", "kind": "binary", "better": "higher"},
        ],
        "splits": {c["id"]: c["split"] for c in CASES},
    }
    (flow_dir / "_state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


VARIANT_DESCRIPTIONS = {
    "baseline": "v4.7.0 基线：仅 4 种宽高比、无 render_config、ocr_erase 强制转不透明 RGB 丢失透明底、compose_pptx/svg 忽略 layers[]、无分层 SVG 与二值掩码工具。",
    "v1": "爬山第 1 步（fig-draw NB3 引擎）：扩展 14 种宽高比与 render_config 400 陷阱拦截，新增 nano_banana.py（v1beta 编译、无损 PNG 二值编辑掩码、2K->8K 印刷 DPI 规划与字体/HEX 锁定）。",
    "v2": "爬山第 2 步（全链路 v4.8.0）：升级 ocr_erase 四通道 RGBA 透明无损抹字，compose_pptx/svg/layout_guard 原生支持 layers[] 多图层栈，新增 nb3_layers.py 直通 3-6 层 RGBA 拆解包与 SVG_LAYERING 转多图层 PPTX。",
}


def run_variant(flow_dir: Path, variant: str) -> float:
    if variant in {"baseline", "v1"}:
        skill_root = flow_dir / "snapshots" / variant
        if not skill_root.is_dir():
            raise FileNotFoundError(f"Snapshot missing: {skill_root}")
    else:
        skill_root = REPO_ROOT

    vdir = flow_dir / variant
    if vdir.exists():
        shutil.rmtree(vdir)
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / "change.md").write_text(f"# {variant}\n\n{VARIANT_DESCRIPTIONS.get(variant, variant)}\n", encoding="utf-8")

    results_path = vdir / "results.jsonl"
    passes = 0
    for case in CASES:
        cid = case["id"]
        case_work = vdir / "runs" / cid
        t0 = time.monotonic()
        grade, checks, explanation = evaluate_case_on_skill(case, skill_root, case_work)
        lat = round(time.monotonic() - t0, 3)
        if grade["overall_pass"] >= 1.0:
            passes += 1
        row = {
            "prompt_id": cid,
            "rep": 0,
            "split": case["split"],
            "tags": case["tags"],
            "prompt": case["prompt"],
            "status": "ok",
            "model": f"nb3-pipeline-{variant}",
            "latency_s": lat,
            "tool_calls": 1,
            "usage": {"input_tokens": 0, "output_tokens": 0},
            "grade": grade,
            "checks": checks,
            "explanation": explanation,
        }
        with results_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        status_str = "PASS" if grade["overall_pass"] >= 1.0 else "FAIL"
        print(f"[{variant}] {status_str} {cid} ({lat:.2f}s)")

    pct = 100.0 * passes / len(CASES)
    print(f"[{variant}] Overall: {passes}/{len(CASES)} ({pct:.1f}%)")
    return pct


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--flow", type=Path, default=DEFAULT_FLOW)
    ap.add_argument("--variants", default="baseline,v1,v2", help="Comma-separated variants to run")
    args = ap.parse_args(argv)

    _init_flow_state(args.flow)
    for v in [x.strip() for x in args.variants.split(",") if x.strip()]:
        run_variant(args.flow, v)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
