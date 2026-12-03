#!/usr/bin/env python3
"""Detect erased text bounding boxes by diffing source.png against a text-erased image.

Produces a draft layout.json with accurate ref_width, ref_height, source_bbox,
fractional x/y/w/h, estimated size_px, and sampled foreground text color so the
caller only fills exact text strings instead of guessing pixel coordinates.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


def _parse_hex(raw: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", raw.strip())
    if not match:
        raise ValueError(f"Expected 6-digit hex color, got {raw!r}")
    h = match.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _dilate_mask(mask, rx: int, ry: int):
    """Dilate a 2D boolean numpy mask horizontally by *rx* and vertically by *ry*."""

    import numpy as np

    h, w = mask.shape
    out_h = mask.copy()
    if rx > 0:
        for dx in range(1, rx + 1):
            out_h[:, dx:] |= mask[:, :-dx]
            out_h[:, :-dx] |= mask[:, dx:]
    out = out_h.copy()
    if ry > 0:
        for dy in range(1, ry + 1):
            out[dy:, :] |= out_h[:-dy, :]
            out[:-dy, :] |= out_h[dy:, :]
    return out


def _connected_boxes(mask) -> list[tuple[int, int, int, int, int]]:
    """Return ``(x0, y0, x1, y1, pixel_area)`` for 4-connected components of *mask*."""

    import numpy as np

    h, w = mask.shape
    parent: list[int] = []
    boxes: list[list[int]] = []  # [x0, y0, x1, y1, area]

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: int, b: int) -> int:
        ra, rb = find(a), find(b)
        if ra == rb:
            return ra
        if ra > rb:
            ra, rb = rb, ra
        parent[rb] = ra
        ba, bb = boxes[ra], boxes[rb]
        ba[0] = min(ba[0], bb[0])
        ba[1] = min(ba[1], bb[1])
        ba[2] = max(ba[2], bb[2])
        ba[3] = max(ba[3], bb[3])
        ba[4] += bb[4]
        return ra

    prev_runs: list[tuple[int, int, int]] = []
    for y in range(h):
        row = mask[y]
        if not np.any(row):
            prev_runs = []
            continue
        padded = np.concatenate(([False], row, [False]))
        diffs = np.flatnonzero(padded[1:] != padded[:-1])
        starts = diffs[0::2]
        ends = diffs[1::2]
        curr_runs: list[tuple[int, int, int]] = []
        p_idx = 0
        p_len = len(prev_runs)
        for s_raw, e_raw in zip(starts, ends):
            s = int(s_raw)
            e = int(e_raw) - 1  # inclusive
            label: int | None = None
            while p_idx < p_len and prev_runs[p_idx][1] < s:
                p_idx += 1
            scan = p_idx
            while scan < p_len and prev_runs[scan][0] <= e:
                other_lbl = prev_runs[scan][2]
                if label is None:
                    label = find(other_lbl)
                else:
                    label = union(label, other_lbl)
                scan += 1
            if label is None:
                label = len(parent)
                parent.append(label)
                boxes.append([s, y, e, y, 0])
            else:
                b = boxes[label]
                b[0] = min(b[0], s)
                b[2] = max(b[2], e)
                b[3] = max(b[3], y)
            boxes[label][4] += e - s + 1
            curr_runs.append((s, e, label))
        prev_runs = curr_runs

    roots = {find(i) for i in range(len(parent))}
    return [(boxes[r][0], boxes[r][1], boxes[r][2], boxes[r][3], boxes[r][4]) for r in sorted(roots)]


def extract_text_boxes(
    source_path: Path,
    clean_path: Path,
    *,
    threshold: float = 28.0,
    key_color: str | None = None,
    key_tolerance: float = 55.0,
    merge_x_px: int | None = None,
    merge_y_px: int = 2,
    min_box_w: int = 6,
    min_box_h: int = 6,
    min_area: int = 12,
    font: str = "Helvetica Neue",
    solid_canvas: bool = False,
) -> dict[str, Any]:
    """Detect text regions by comparing *source_path* and *clean_path*."""

    import numpy as np
    from PIL import Image

    with Image.open(source_path) as src_im:
        src_rgb = np.asarray(src_im.convert("RGB"), dtype=np.float32)
    src_h, src_w = src_rgb.shape[:2]

    with Image.open(clean_path) as cln_im:
        if cln_im.size != (src_w, src_h):
            cln_im = cln_im.resize((src_w, src_h), Image.Resampling.BILINEAR)
        cln_rgb = np.asarray(cln_im.convert("RGB"), dtype=np.float32)

    diff = np.max(np.abs(src_rgb - cln_rgb), axis=2)
    mask = diff >= float(threshold)

    if key_color:
        key_arr = np.array(_parse_hex(key_color), dtype=np.float32)
        key_dist = np.max(np.abs(cln_rgb - key_arr), axis=2)
        # Do not treat pure chroma-key backdrop in frame_raw as erased text unless
        # source actually differs significantly inside a solid region; however, when
        # key_color is present, large backdrop swaps can dominate if frame shifted.
        # Keep pixels that are NOT key_color in clean, OR are genuinely text-like high-freq diffs.
        non_key = key_dist > float(key_tolerance)
        if np.any(non_key):
            mask &= non_key

    rx = merge_x_px if merge_x_px is not None else max(4, min(14, src_w // 120))
    dilated = _dilate_mask(mask, rx=rx, ry=max(0, merge_y_px))
    raw_boxes = _connected_boxes(dilated)

    items: list[dict[str, Any]] = []
    for x0, y0, x1, y1, _area in raw_boxes:
        sub_mask = mask[y0 : y1 + 1, x0 : x1 + 1]
        ys, xs = np.nonzero(sub_mask)
        if len(xs) < min_area:
            continue
        tx0 = int(x0 + int(xs.min()))
        ty0 = int(y0 + int(ys.min()))
        tx1 = int(x0 + int(xs.max()))
        ty1 = int(y0 + int(ys.max()))
        bw = tx1 - tx0 + 1
        bh = ty1 - ty0 + 1
        if bw < min_box_w or bh < min_box_h:
            continue
        # Ignore giant region-sized background shifts (>45% canvas width & >30% height).
        if bw > 0.45 * src_w and bh > 0.30 * src_h:
            continue

        # Sample representative text color from top-contrast diff pixels inside the box.
        box_diff = diff[ty0 : ty1 + 1, tx0 : tx1 + 1][mask[ty0 : ty1 + 1, tx0 : tx1 + 1]]
        box_src = src_rgb[ty0 : ty1 + 1, tx0 : tx1 + 1][mask[ty0 : ty1 + 1, tx0 : tx1 + 1]]
        if len(box_diff) > 0:
            cutoff = np.percentile(box_diff, 65)
            strong = box_src[box_diff >= cutoff]
            med = np.median(strong if len(strong) > 0 else box_src, axis=0)
            color_hex = "#{:02x}{:02x}{:02x}".format(
                int(round(med[0])), int(round(med[1])), int(round(med[2]))
            )
        else:
            color_hex = "#1E293B"

        pad_x = max(2, min(8, bh // 4))
        pad_y = max(1, min(4, bh // 6))
        bx = max(0, tx0 - pad_x)
        by = max(0, ty0 - pad_y)
        bw_padded = min(src_w - bx, bw + 2 * pad_x)
        bh_padded = min(src_h - by, bh + 2 * pad_y)
        size_px = max(8, int(round(bh * 0.85)))

        items.append(
            {
                "text": "TODO",
                "x": round(bx / src_w, 6),
                "y": round(by / src_h, 6),
                "w": round(bw_padded / src_w, 6),
                "h": round(bh_padded / src_h, 6),
                "source_bbox": [bx, by, bw_padded, bh_padded],
                "size_px": size_px,
                "color": color_hex,
                "bold": False,
                "align": "center",
                "valign": "middle",
                "font": font,
            }
        )

    # Sort roughly by visual row bands, then left-to-right.
    items.sort(key=lambda it: (it["source_bbox"][1] // 16, it["source_bbox"][0]))

    layout: dict[str, Any] = {
        "units": "fraction",
        "ref_width": src_w,
        "ref_height": src_h,
        "texts": items,
    }
    if solid_canvas:
        layout["background"] = clean_path.name
    else:
        layout["background"] = "background.png"
        layout["frame"] = "frame.png"
    return layout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="Original figure image with text")
    parser.add_argument("--clean", required=True, type=Path, help="Text-erased figure or frame image")
    parser.add_argument("--out", required=True, type=Path, help="Output draft layout.json path")
    parser.add_argument("--font", default="Helvetica Neue", help="Font family from pick_font.py")
    parser.add_argument("--threshold", type=float, default=28.0, help="Chebyshev RGB diff threshold")
    parser.add_argument("--key-color", default=None, help="Optional chroma-key hex to mask out")
    parser.add_argument("--merge-x", type=int, default=None, help="Horizontal merge radius in px")
    parser.add_argument("--solid-canvas", action="store_true", help="Emit 1-layer solid-canvas layout")
    args = parser.parse_args(argv)

    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError as exc:
        print(f"Error: Pillow and numpy are required ({exc}).", file=sys.stderr)
        return 2

    if not args.source.is_file():
        print(f"Error: source not found: {args.source}", file=sys.stderr)
        return 2
    if not args.clean.is_file():
        print(f"Error: clean image not found: {args.clean}", file=sys.stderr)
        return 2

    layout = extract_text_boxes(
        args.source,
        args.clean,
        threshold=args.threshold,
        key_color=args.key_color,
        merge_x_px=args.merge_x,
        font=args.font,
        solid_canvas=args.solid_canvas,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(layout, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Detected {len(layout['texts'])} text box candidate(s) -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
