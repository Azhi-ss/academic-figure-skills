#!/usr/bin/env python3
"""Nano Banana 3 (gemini-nano-banana-3) production adapter, mask builder, and 8K DPI planner.

Supports zero-dependency Python 3.9+ stdlib operation for:
  1. Lossless binary edit-mask PNG generation (`#FFFFFF` edit regions on `#000000` frozen
     canvas matching base-image pixel dimensions) from RenderAudit@2 defects, fig-pptx
     layout.json text boxes (`needs_review` / `inpaint` / all), or explicit `--box` coords.
  2. Print-resolution & cost planning across `512`, `1K`, `2K`, `4K`, and `8K` tiers for
     academic column widths (e.g., 85 mm single-column or 183 mm two-column @ 600+ DPI),
     recommending fast `1K`/`2K` audit drafts followed by `task="upscale"` to `4K`/`8K`.
  3. Validated `google-genai >= 3.8.0` (`http_options={"api_version": "v1beta"}`) request
     compilation for all five Nano Banana 3 workflows:
       - `generate`: opaque or native RGBA `background="TRANSPARENT"` PNG with named-font
         and exact HEX palette locking across 14 aspect ratios or custom `WxH`;
       - `svg_layering`: `task="svg_layering"` outputting editable layered `image/svg+xml`;
       - `decompose_layers`: prompt-driven 3-6 full-canvas RGBA layer decomposition with
         inpainted backdrops behind foreground elements;
       - `masked_edit`: bounded zero-drift edits with `reference_type="base_image"` +
         lossless PNG `reference_type="mask"`;
       - `upscale`: content-preserving `task="upscale"` up to `4K` or `8K` post-RenderAudit.
  4. Optional live execution (`--execute`) when `google-genai >= 3.8.0` and API credentials
     (`GEMINI_API_KEY`, `GOOGLE_API_KEY`, or `GOOGLE_CLOUD_PROJECT`) are present.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import os
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

DEFAULT_MODEL_ID = "gemini-nano-banana-3"
REQUIRED_API_VERSION = "v1beta"

ASPECT_RATIOS: dict[str, tuple[int, int]] = {
    "1:1": (1, 1),
    "16:9": (16, 9),
    "9:16": (9, 16),
    "4:3": (4, 3),
    "3:4": (3, 4),
    "3:2": (3, 2),
    "2:3": (2, 3),
    "21:9": (21, 9),
    "4:5": (4, 5),
    "5:4": (5, 4),
    "4:1": (4, 1),
    "1:4": (1, 4),
    "8:1": (8, 1),
    "1:8": (1, 8),
}

TIER_LONG_EDGE: dict[str, int] = {
    "512": 512,
    "1K": 1376,
    "2K": 2752,
    "4K": 3840,
    "8K": 7680,
}

# Approximate Gemini API output pricing (USD per image, Dec 2026 reference)
TIER_EST_USD: dict[str, float] = {
    "512": 0.0200,
    "1K": 0.0336,
    "2K": 0.0672,
    "4K": 0.1344,
    "8K": 0.3402,
}

CUSTOM_SIZE_RE = re.compile(r"^([1-9][0-9]{2,4})x([1-9][0-9]{2,4})$")


def read_image_dimensions(path: Path) -> tuple[int, int, str]:
    """Read `(width, height, fmt)` from PNG or JPEG using pure Python stdlib."""

    data = path.read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w = int.from_bytes(data[16:20], "big")
        h = int.from_bytes(data[20:24], "big")
        return w, h, "png"
    if data[:2] == b"\xff\xd8":
        idx = 2
        n = len(data)
        while idx + 4 < n:
            if data[idx] != 0xFF:
                idx += 1
                continue
            while idx < n and data[idx] == 0xFF:
                idx += 1
            if idx >= n:
                break
            marker = data[idx]
            idx += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if idx + 2 > n:
                break
            seg_len = int.from_bytes(data[idx : idx + 2], "big")
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if idx + 7 <= n:
                    h = int.from_bytes(data[idx + 3 : idx + 5], "big")
                    w = int.from_bytes(data[idx + 5 : idx + 7], "big")
                    return w, h, "jpeg"
            idx += seg_len
    raise ValueError(f"Unsupported or corrupt image format (expected PNG or JPEG): {path}")


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def write_lossless_grayscale_png(width: int, height: int, rows: list[bytes], out_path: Path) -> Path:
    """Write an 8-bit grayscale lossless PNG using pure Python stdlib (`zlib` + `struct`)."""

    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid PNG dimensions: {width}x{height}")
    if len(rows) != height:
        raise ValueError(f"Expected {height} scanlines, got {len(rows)}")

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw = bytearray()
    for row in rows:
        if len(row) != width:
            raise ValueError(f"Scanline length {len(row)} != width {width}")
        raw.append(0)  # Filter type 0 (None)
        raw.extend(row)
    compressed = zlib.compress(bytes(raw), level=9)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)
    return out_path


def build_lossless_mask_png(
    width: int,
    height: int,
    boxes: list[tuple[float, float, float, float] | list[float]],
    out_path: Path,
    *,
    normalized: bool = False,
    pad_px: int = 4,
) -> dict[str, Any]:
    """Build a Nano Banana 3 lossless PNG mask (`255` white = edit, `0` black = keep)."""

    if width <= 0 or height <= 0:
        raise ValueError(f"Mask dimensions must be positive, got {width}x{height}")
    grid = [bytearray(width) for _ in range(height)]
    applied: list[list[int]] = []

    for box in boxes:
        if len(box) != 4:
            raise ValueError(f"Each mask box must have 4 numbers [x, y, w, h], got {box!r}")
        bx, by, bw, bh = [float(v) for v in box]
        if normalized:
            x0 = int(math.floor(bx * width)) - pad_px
            y0 = int(math.floor(by * height)) - pad_px
            x1 = int(math.ceil((bx + bw) * width)) + pad_px
            y1 = int(math.ceil((by + bh) * height)) + pad_px
        else:
            x0 = int(math.floor(bx)) - pad_px
            y0 = int(math.floor(by)) - pad_px
            x1 = int(math.ceil(bx + bw)) + pad_px
            y1 = int(math.ceil(by + bh)) + pad_px

        cx0 = max(0, min(width, x0))
        cy0 = max(0, min(height, y0))
        cx1 = max(0, min(width, x1))
        cy1 = max(0, min(height, y1))
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        span = cx1 - cx0
        white_run = b"\xff" * span
        for y in range(cy0, cy1):
            grid[y][cx0:cx1] = white_run
        applied.append([cx0, cy0, cx1 - cx0, cy1 - cy0])

    write_lossless_grayscale_png(width, height, [bytes(r) for r in grid], out_path)
    editable_px = sum(row.count(255) for row in grid)
    total_px = width * height
    return {
        "mask_path": str(out_path),
        "width": width,
        "height": height,
        "format": "png",
        "boxes_applied": len(applied),
        "applied_bboxes_px": applied,
        "editable_area_ratio": round(editable_px / max(1, total_px), 6),
        "frozen_area_ratio": round(1.0 - (editable_px / max(1, total_px)), 6),
    }


def extract_boxes_from_layout(
    layout_data: dict[str, Any],
    *,
    scope: str = "review_or_complex",
) -> tuple[list[list[float]], bool]:
    """Extract `[x, y, w, h]` boxes from `fig-pptx` layout.json (`(boxes, is_normalized)`)."""

    slides = layout_data.get("slides")
    if isinstance(slides, list) and slides:
        texts = slides[0].get("texts") or []
    else:
        texts = layout_data.get("texts") or []

    units = str(layout_data.get("units", "fraction"))
    boxes: list[list[float]] = []
    for item in texts:
        if not isinstance(item, dict):
            continue
        if scope == "needs_review" and not item.get("needs_review"):
            continue
        if scope == "review_or_complex" and not (
            item.get("needs_review") or item.get("erase_mode") == "inpaint"
        ):
            continue
        sb = item.get("source_bbox")
        if isinstance(sb, list) and len(sb) == 4:
            boxes.append([float(v) for v in sb])
            is_norm = False
        elif all(k in item for k in ("x", "y", "w", "h")):
            boxes.append([float(item["x"]), float(item["y"]), float(item["w"]), float(item["h"])])
            is_norm = units != "px"
        else:
            continue
    if boxes and all(isinstance(t.get("source_bbox"), list) for t in texts if isinstance(t, dict) and (scope == "all" or t.get("needs_review") or t.get("erase_mode") == "inpaint")):
        return boxes, False
    return boxes, (units != "px")


def extract_boxes_from_audit(audit_data: dict[str, Any]) -> tuple[list[list[float]], bool]:
    """Extract defect bounding boxes (`bbox` or `region_bbox`) from RenderAudit JSON."""

    boxes: list[list[float]] = []
    normalized_flags: list[bool] = []

    def harvest(items: Any) -> None:
        if not isinstance(items, list):
            return
        for entry in items:
            if not isinstance(entry, dict):
                continue
            status = str(entry.get("status", "")).lower()
            if status in {"pass", "ok", "verified"}:
                continue
            bb = entry.get("bbox") or entry.get("region_bbox") or entry.get("edit_bbox")
            if isinstance(bb, list) and len(bb) == 4:
                vals = [float(v) for v in bb]
                is_norm = all(0.0 <= v <= 1.0 for v in vals) and max(vals[2], vals[3]) <= 1.0
                boxes.append(vals)
                normalized_flags.append(is_norm)

    for key in ("defects", "issues", "components", "connections", "text_checks", "repair_targets"):
        harvest(audit_data.get(key))
    is_norm = bool(normalized_flags) and all(normalized_flags)
    return boxes, is_norm


def estimate_tier_pixels(aspect_ratio: str, tier: str) -> tuple[int, int]:
    """Compute pixel `(width, height)` for an aspect ratio and NB3 resolution tier."""

    m = CUSTOM_SIZE_RE.match(tier)
    if m:
        return int(m.group(1)), int(m.group(2))
    if tier not in TIER_LONG_EDGE:
        raise ValueError(f"Unknown resolution tier: {tier!r}")
    long_edge = TIER_LONG_EDGE[tier]
    rw, rh = ASPECT_RATIOS.get(aspect_ratio, (16, 9))
    if rw >= rh:
        w = long_edge
        h = max(64, int(round(long_edge * rh / rw / 8.0) * 8))
    else:
        h = long_edge
        w = max(64, int(round(long_edge * rw / rh / 8.0) * 8))
    return w, h


def plan_print_resolution(
    final_width_mm: float,
    aspect_ratio: str = "16:9",
    *,
    target_dpi: int = 600,
    draft_tier: str = "2K",
) -> dict[str, Any]:
    """Compute DPI across NB3 tiers for an academic figure width in mm and pick optimal upscale."""

    if final_width_mm <= 0:
        raise ValueError("final_width_mm must be > 0")
    width_in = final_width_mm / 25.4
    required_px = int(math.ceil(width_in * target_dpi))

    tiers_summary: dict[str, dict[str, Any]] = {}
    recommended_upscale = "8K"
    picked = False
    for tier in ("1K", "2K", "4K", "8K"):
        tw, th = estimate_tier_pixels(aspect_ratio, tier)
        dpi = round(tw / width_in, 1)
        tiers_summary[tier] = {
            "pixels": [tw, th],
            "effective_dpi": dpi,
            "meets_target_dpi": dpi >= target_dpi,
            "est_usd": TIER_EST_USD[tier],
        }
        if dpi >= target_dpi and not picked:
            recommended_upscale = tier
            picked = True

    # Two-stage cost (e.g. 2 draft rounds at 1K/2K + 1 final upscale) vs naive 3 rounds at 8K
    draft_usd = TIER_EST_USD.get(draft_tier, 0.0672)
    final_usd = TIER_EST_USD[recommended_upscale]
    two_stage_3round_usd = round(2 * draft_usd + final_usd, 4)
    naive_8k_3round_usd = round(3 * TIER_EST_USD["8K"], 4)

    return {
        "final_width_mm": final_width_mm,
        "final_width_in": round(width_in, 3),
        "aspect_ratio": aspect_ratio,
        "target_dpi": target_dpi,
        "required_width_px": required_px,
        "recommended_draft_size": draft_tier if draft_tier in {"1K", "2K"} else "2K",
        "recommended_upscale_target": recommended_upscale,
        "tiers": tiers_summary,
        "cost_comparison_3_rounds_usd": {
            "two_stage_draft_then_upscale": two_stage_3round_usd,
            "naive_direct_8k_every_round": naive_8k_3round_usd,
            "savings_pct": round(100.0 * (1.0 - two_stage_3round_usd / naive_8k_3round_usd), 1),
        },
    }


def _collect_hex_palette(spec: dict[str, Any]) -> list[str]:
    seen: list[str] = []
    roles = spec.get("semantic_color_roles") or {}
    if isinstance(roles, dict):
        for val in roles.values():
            if isinstance(val, str) and val.startswith("#") and val not in seen:
                seen.append(val)
            elif isinstance(val, dict):
                for sub in val.values():
                    if isinstance(sub, str) and sub.startswith("#") and sub not in seen:
                        seen.append(sub)
    return seen


def build_layer_decomposition_prompt(spec: dict[str, Any]) -> str:
    """Build a prompt-driven Nano Banana 3 4-layer RGBA decomposition instruction."""

    rc = spec.get("render_config") or {}
    targets = rc.get("layer_targets") or [
        "01_background_and_semantic_zones",
        "02_module_cards_and_scientific_vignettes",
        "03_directional_connectors_and_badges",
        "04_isolated_typography_alpha",
    ]
    joined = ", ".join(f"({idx}) {name}" for idx, name in enumerate(targets, 1))
    return (
        f"Decompose this scientific architecture figure into {len(targets)} pixel-aligned "
        f"full-canvas RGBA PNG layers in exact back-to-front order: {joined}. "
        "Cleanly inpaint the hidden backdrop behind foreground cards, connectors, and text "
        "on each lower layer so every foreground layer has crisp transparent alpha edges "
        "and can be moved or hidden independently without leaving holes or ghost lettering."
    )


def compile_nb3_request(
    spec: dict[str, Any],
    *,
    mode: str | None = None,
    base_image: Path | None = None,
    mask_image: Path | None = None,
    edit_instruction: str | None = None,
) -> dict[str, Any]:
    """Compile a validated FigureSpec@1 into a Nano Banana 3 (`v1beta`) API request bundle."""

    rc = dict(spec.get("render_config") or {})
    task_mode = mode or rc.get("task") or "generate"
    model_id = str(rc.get("model") or DEFAULT_MODEL_ID)
    api_version = str(rc.get("api_version") or REQUIRED_API_VERSION)
    background = str(rc.get("background") or "opaque").lower()
    image_size = str(rc.get("image_size") or "2K")
    upscale_target = rc.get("upscale_target")
    named_font = rc.get("named_font")
    aspect_ratio = str(spec.get("aspect_ratio") or "16:9")
    output_path = str(spec.get("output_path") or "figure.png")
    out_ext = Path(output_path).suffix.lower()

    if api_version != REQUIRED_API_VERSION and (
        background == "transparent" or task_mode in {"svg_layering", "decompose_layers", "upscale", "masked_edit"}
    ):
        raise ValueError(
            f"Nano Banana 3 feature (background={background!r}, task={task_mode!r}) requires "
            f"api_version={REQUIRED_API_VERSION!r}; v1 rejects ImageConfig.background/task with HTTP 400."
        )

    if background == "transparent" and out_ext in {".jpg", ".jpeg"}:
        raise ValueError(
            f"Transparent background requires PNG or SVG output_path, got JPEG: {output_path}"
        )

    if task_mode == "svg_layering" and out_ext != ".svg":
        if mode == "svg_layering":
            output_path = str(Path(output_path).with_suffix(".svg"))
            out_ext = ".svg"
        else:
            raise ValueError(
                f"task='svg_layering' requires .svg output_path, got: {output_path}"
            )

    is_custom_px = bool(CUSTOM_SIZE_RE.match(image_size))
    if is_custom_px and aspect_ratio != "custom":
        raise ValueError(
            f"Custom pixel image_size={image_size!r} cannot be combined with aspect_ratio={aspect_ratio!r}; "
            "set aspect_ratio='custom' in FigureSpec."
        )

    # Assemble enhanced Nano Banana 3 prompt controls
    base_prompt = str(spec.get("prompt") or "").strip()
    enhancements: list[str] = []
    if named_font:
        enhancements.append(f"Set all figure typography cleanly in {named_font}.")
    hex_tokens = _collect_hex_palette(spec)
    if hex_tokens:
        enhancements.append("Lock exact brand/semantic HEX colors: " + ", ".join(hex_tokens[:10]) + ".")

    if task_mode == "decompose_layers":
        compiled_prompt = build_layer_decomposition_prompt(spec)
        mime_type = "image/png"
    elif task_mode == "masked_edit":
        if not edit_instruction:
            edit_instruction = "Apply the requested localized repair strictly inside the white mask region while keeping all unmasked regions pixel-identical."
        compiled_prompt = edit_instruction.strip()
        mime_type = "image/png"
    elif task_mode == "upscale":
        target_sz = str(upscale_target or (image_size if image_size in {"2K", "4K", "8K"} else "8K"))
        compiled_prompt = "Upscale this accepted scientific figure while preserving exact text glyphs, line weights, and colors without altering content."
        image_size = target_sz
        mime_type = "image/png"
    else:
        if background == "transparent":
            enhancements.append(
                "Render all modules, connectors, and labels on a clean native transparent RGBA alpha background with crisp anti-aliased silhouettes and no rectangular backdrop card."
            )
        if task_mode == "svg_layering":
            enhancements.append(
                "Structure the illustration as clean separate vector SVG layers for background zones, module cards, directional connectors, and live editable text labels."
            )
            mime_type = "image/svg+xml"
        else:
            mime_type = "image/png" if (background == "transparent" or out_ext != ".jpg") else "image/jpeg"
        compiled_prompt = " ".join([p for p in [base_prompt, *enhancements] if p]).strip()

    image_config: dict[str, Any] = {
        "image_size": image_size,
        "background": background.upper(),
    }
    if not is_custom_px and aspect_ratio != "custom":
        image_config["aspect_ratio"] = aspect_ratio
    if task_mode == "svg_layering":
        image_config["task"] = "svg_layering"
    elif task_mode == "upscale":
        image_config["task"] = "upscale"

    references_meta: list[dict[str, Any]] = []
    if base_image is not None:
        bw, bh, bfmt = read_image_dimensions(base_image)
        references_meta.append(
            {
                "reference_type": "base_image",
                "path": str(base_image.resolve()),
                "width": bw,
                "height": bh,
                "format": bfmt,
            }
        )
        if mask_image is not None:
            mw, mh, mfmt = read_image_dimensions(mask_image)
            if mfmt != "png":
                raise ValueError(f"Nano Banana 3 mask must be a lossless PNG, got {mfmt}: {mask_image}")
            if (mw, mh) != (bw, bh):
                raise ValueError(
                    f"Mask dimensions ({mw}x{mh}) do not match base_image ({bw}x{bh})"
                )
            references_meta.append(
                {
                    "reference_type": "mask",
                    "path": str(mask_image.resolve()),
                    "width": mw,
                    "height": mh,
                    "format": mfmt,
                }
            )
    elif task_mode == "masked_edit":
        mask_cfg = rc.get("mask_path")
        if not mask_cfg:
            raise ValueError("masked_edit requires --base-image and --mask-image (or render_config.mask_path)")

    dpi_plan = None
    if spec.get("final_width_mm") and aspect_ratio in ASPECT_RATIOS:
        dpi_plan = plan_print_resolution(
            float(spec["final_width_mm"]),
            aspect_ratio,
            draft_tier=image_size if image_size in {"1K", "2K"} else "2K",
        )

    return {
        "sdk": "google-genai>=3.8.0",
        "client_options": {"http_options": {"api_version": REQUIRED_API_VERSION}},
        "model": model_id,
        "mode": task_mode,
        "mime_type": mime_type,
        "prompt": compiled_prompt,
        "image_config": image_config,
        "references": references_meta,
        "output_path": output_path,
        "upscale_target": upscale_target,
        "print_dpi_plan": dpi_plan,
    }


def execute_nb3_request(bundle: dict[str, Any], out_dir: Path | None = None) -> dict[str, Any]:
    """Execute a compiled Nano Banana 3 request via `google-genai >= 3.8.0` (`v1beta`)."""

    try:
        from google import genai  # type: ignore
        from google.genai import types  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "google-genai>=3.8.0 is not installed. Run with:\n"
            "  uv run --with 'google-genai>=3.8.0' python3 fig-draw/scripts/nano_banana.py ..."
        ) from exc

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    project = os.environ.get("GOOGLE_CLOUD_PROJECT")
    http_opts = bundle["client_options"]["http_options"]
    if project and not api_key:
        client = genai.Client(vertexai=True, project=project, location="global", http_options=http_opts)
    elif api_key:
        client = genai.Client(api_key=api_key, http_options=http_opts)
    else:
        raise RuntimeError(
            "Missing API credentials: set GEMINI_API_KEY (AI Studio) or GOOGLE_CLOUD_PROJECT (Vertex AI)."
        )

    target_out = Path(bundle["output_path"])
    dest_dir = out_dir or target_out.parent
    dest_dir.mkdir(parents=True, exist_ok=True)

    icfg_kwargs = dict(bundle["image_config"])
    img_cfg = types.ImageConfig(**icfg_kwargs)

    contents: list[Any] = []
    for ref in bundle.get("references", []):
        ref_path = Path(ref["path"])
        mime = "image/png" if ref["format"] == "png" else "image/jpeg"
        part = types.Part.from_bytes(data=ref_path.read_bytes(), mime_type=mime)
        contents.append(part)
    contents.append(bundle["prompt"])

    resp = client.models.generate_content(
        model=bundle["model"],
        contents=contents,
        config=types.GenerateContentConfig(
            response_modalities=["TEXT", "IMAGE"],
            image_config=img_cfg,
        ),
    )

    saved_files: list[str] = []
    layer_idx = 0
    for part in getattr(resp, "parts", []) or []:
        inline = getattr(part, "inline_data", None)
        if not inline or not getattr(inline, "data", None):
            continue
        raw = inline.data if isinstance(inline.data, (bytes, bytearray)) else base64.b64decode(inline.data)
        pmime = str(getattr(inline, "mime_type", "") or bundle["mime_type"])
        if pmime == "image/svg+xml" or bundle["mode"] == "svg_layering":
            out_file = target_out if target_out.suffix.lower() == ".svg" else dest_dir / f"{target_out.stem}.svg"
            out_file.write_bytes(bytes(raw))
            saved_files.append(str(out_file))
        elif bundle["mode"] == "decompose_layers":
            out_file = dest_dir / f"layer_{layer_idx:02d}.png"
            out_file.write_bytes(bytes(raw))
            saved_files.append(str(out_file))
            layer_idx += 1
        else:
            out_file = target_out if layer_idx == 0 else dest_dir / f"{target_out.stem}_{layer_idx:02d}.png"
            out_file.write_bytes(bytes(raw))
            saved_files.append(str(out_file))
            layer_idx += 1

    if not saved_files:
        raise RuntimeError("Nano Banana 3 API returned zero image/SVG blocks.")
    return {"saved_files": saved_files, "count": len(saved_files), "mode": bundle["mode"]}


def _parse_box_arg(raw: str) -> list[float]:
    parts = [float(x.strip()) for x in raw.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError(f"--box expects 'x,y,w,h', got {raw!r}")
    return parts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_mask = sub.add_parser("mask", help="Build lossless PNG binary edit mask for Nano Banana 3")
    p_mask.add_argument("--base-image", type=Path, help="Base image path to match exact (width, height)")
    p_mask.add_argument("--size", help="Explicit WxH if --base-image is omitted (e.g. 1376x768)")
    p_mask.add_argument("--from-layout", type=Path, help="Extract text boxes from fig-pptx layout.json")
    p_mask.add_argument(
        "--scope",
        choices=("review_or_complex", "needs_review", "all"),
        default="review_or_complex",
        help="Which boxes to include from --from-layout",
    )
    p_mask.add_argument("--from-audit", type=Path, help="Extract defect bboxes from RenderAudit JSON")
    p_mask.add_argument("--box", action="append", type=_parse_box_arg, default=[], help="Explicit x,y,w,h box")
    p_mask.add_argument("--normalized", action="store_true", help="Treat --box coordinates as 0..1 fractions")
    p_mask.add_argument("--pad", type=int, default=4, help="Padding in pixels around each edit box")
    p_mask.add_argument("--out", required=True, type=Path, help="Output lossless .png mask path")

    p_plan = sub.add_parser("plan-dpi", help="Plan 1K/2K draft + 4K/8K upscale DPI & cost for academic print")
    p_plan.add_argument("--width-mm", type=float, default=183.0, help="Target figure width in mm (85 or 183)")
    p_plan.add_argument("--aspect-ratio", default="16:9", choices=sorted(ASPECT_RATIOS.keys()))
    p_plan.add_argument("--target-dpi", type=int, default=600)
    p_plan.add_argument("--draft-tier", default="2K", choices=("1K", "2K"))

    p_comp = sub.add_parser("compile", help="Compile FigureSpec@1 into Nano Banana 3 v1beta request JSON")
    p_comp.add_argument("spec", type=Path, help="FigureSpec@1 JSON file")
    p_comp.add_argument(
        "--mode",
        choices=("generate", "svg_layering", "decompose_layers", "masked_edit", "upscale"),
        default=None,
    )
    p_comp.add_argument("--base-image", type=Path, default=None)
    p_comp.add_argument("--mask-image", type=Path, default=None)
    p_comp.add_argument("--edit-instruction", default=None)
    p_comp.add_argument("--out", type=Path, default=None, help="Write compiled request bundle JSON")
    p_comp.add_argument("--execute", action="store_true", help="Execute live against gemini-nano-banana-3")
    p_comp.add_argument("--out-dir", type=Path, default=None, help="Output directory for --execute artifacts")

    args = ap.parse_args(argv)

    try:
        if args.cmd == "mask":
            if args.base_image:
                w, h, _ = read_image_dimensions(args.base_image)
            elif args.size and CUSTOM_SIZE_RE.match(args.size):
                m = CUSTOM_SIZE_RE.match(args.size)
                assert m is not None
                w, h = int(m.group(1)), int(m.group(2))
            else:
                raise ValueError("Provide --base-image or --size WxH")

            boxes: list[list[float]] = []
            is_norm = bool(args.normalized)
            if args.from_layout:
                ldata = json.loads(args.from_layout.read_text(encoding="utf-8"))
                lboxes, lnorm = extract_boxes_from_layout(ldata, scope=args.scope)
                boxes.extend(lboxes)
                is_norm = lnorm
            if args.from_audit:
                adata = json.loads(args.from_audit.read_text(encoding="utf-8"))
                aboxes, anorm = extract_boxes_from_audit(adata)
                boxes.extend(aboxes)
                is_norm = anorm
            if args.box:
                boxes.extend(args.box)

            res = build_lossless_mask_png(w, h, boxes, args.out, normalized=is_norm, pad_px=args.pad)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "plan-dpi":
            plan = plan_print_resolution(
                args.width_mm,
                args.aspect_ratio,
                target_dpi=args.target_dpi,
                draft_tier=args.draft_tier,
            )
            print(json.dumps(plan, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "compile":
            spec = json.loads(args.spec.read_text(encoding="utf-8"))
            bundle = compile_nb3_request(
                spec,
                mode=args.mode,
                base_image=args.base_image,
                mask_image=args.mask_image,
                edit_instruction=args.edit_instruction,
            )
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if args.execute:
                exec_res = execute_nb3_request(bundle, out_dir=args.out_dir)
                bundle["execution"] = exec_res
            print(json.dumps(bundle, ensure_ascii=False, indent=2))
            return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
