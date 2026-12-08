#!/usr/bin/env python3
"""Compose an editable hybrid .svg (and optional vector-text .pdf) from layout.json.

Reuses the exact same layout.json schema as compose_pptx.py:
  embedded lossless background (+ optional frame) -> crisp vector <text>/<tspan> overlay

Zero third-party Python dependencies for SVG output. When --out-pdf is specified,
automatically invokes rsvg-convert, inkscape, or cairosvg if available to export
a publication-ready vector-text PDF for Overleaf / LaTeX / Figma workflows.

Usage:
    python3 scripts/compose_svg.py layout.json figure.svg
    python3 scripts/compose_svg.py layout.json figure.svg --out-pdf figure.pdf
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as _xml_escape

EXTRA_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")
SLIDE_KEYS = {"background", "frame", "layers", "shapes", "icons", "texts"}


def _die(msg: str, code: int = 2) -> None:
    print(f"Error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def _find_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in EXTRA_BIN_DIRS:
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _load_deck(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if "slides" not in data:
        slide = {k: data[k] for k in SLIDE_KEYS if k in data}
        deck = {k: v for k, v in data.items() if k not in SLIDE_KEYS}
        deck["slides"] = [slide]
        data = deck
    data.setdefault("units", "fraction")
    data.setdefault("assets_dir", str(path.parent))
    return data


def _resolve(assets_dir: Path, file: str) -> Path:
    p = Path(file)
    return p if p.is_absolute() else (assets_dir / p)


def _image_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg"
    if ext == ".webp":
        return "image/webp"
    if ext == ".gif":
        return "image/gif"
    return "image/png"


def _hex_color(raw: Any, default: str = "#111111") -> str:
    if not isinstance(raw, str):
        return default
    v = raw.strip().lstrip("#")
    if len(v) == 3 and all(c in "0123456789abcdefABCDEF" for c in v):
        v = "".join(c * 2 for c in v)
    if len(v) == 6 and all(c in "0123456789abcdefABCDEF" for c in v):
        return f"#{v.lower()}"
    return default


def _px_coord(deck: dict[str, Any], item: dict[str, Any], key: str, ref: float) -> float:
    val = float(item[key])
    if deck["units"] == "px":
        return val
    return val * ref


def _font_size_px(item: dict[str, Any], ref_h: float, sh_in: float, default: float = 18.0) -> float:
    if item.get("size_px") is not None:
        return float(item["size_px"])
    if item.get("size_ratio") is not None:
        return float(item["size_ratio"]) * ref_h
    if item.get("size_pct") is not None:
        return float(item["size_pct"]) / 100.0 * ref_h
    if item.get("size") is not None:
        return float(item["size"]) * ref_h / max(1.0, sh_in * 72.0)
    return float(default)


def _size_was_explicit(info: dict[str, Any]) -> bool:
    return any(info.get(k) is not None for k in ("size", "size_ratio", "size_pct", "size_px"))


def _font_stack(family: str) -> str:
    cleaned = family.strip() or "Helvetica Neue"
    low = cleaned.lower()
    if any(k in low for k in ("serif", "times", "georgia", "song")):
        fallback = "Georgia, 'Noto Serif CJK SC', serif"
    elif any(k in low for k in ("comic", "chalkboard", "hand", "kaiti")):
        fallback = "'Comic Sans MS', 'Kaiti SC', cursive, sans-serif"
    else:
        fallback = "'Helvetica Neue', Arial, 'PingFang SC', 'Noto Sans CJK SC', sans-serif"
    return f"'{cleaned}', {fallback}"


def build_slide_svg(
    deck: dict[str, Any],
    slide: dict[str, Any],
    *,
    embed_images: bool = True,
) -> str:
    """Render a single slide dict to a standalone SVG string."""

    if slide.get("icons"):
        _die(
            "icons[] is removed. Do not slice figures into tiles; "
            "keep one complete background/frame image and put lettering in texts[]."
        )

    assets_dir = Path(deck["assets_dir"])
    w = int(round(float(deck.get("ref_width") or (float(deck.get("slide_width_in", 13.333)) * 96.0))))
    h = int(round(float(deck.get("ref_height") or (float(deck.get("slide_height_in", 7.5)) * 96.0))))
    sh_in = float(deck.get("slide_height_in") or (h / 96.0))

    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" '
            f'xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {w} {h}" width="{w}" height="{h}">'
        ),
        "  <g id=\"raster-layers\">",
    ]

    def _emit_svg_img(lp: Path, raw_ref: str, el_id: str, ix: float, iy: float, iw: float, ih: float, opacity: float = 1.0, role: str = "") -> None:
        if embed_images:
            b64 = base64.b64encode(lp.read_bytes()).decode("ascii")
            href = f"data:{_image_mime(lp)};base64,{b64}"
        else:
            href = _xml_escape(raw_ref, {'"': "&quot;"})
        safe_id = _xml_escape(el_id, {'"': "&quot;"})
        op_attr = f' opacity="{max(0.0, min(1.0, opacity)):.3f}"' if opacity < 0.999 else ""
        role_attr = f' data-role="{_xml_escape(role, {chr(34): "&quot;"})}"' if role else ""
        parts.append(f'    <g id="group-{safe_id}"{role_attr}>')
        parts.append(
            f'      <image id="{safe_id}" x="{ix:.2f}" y="{iy:.2f}" width="{iw:.2f}" height="{ih:.2f}"'
            f'{op_attr} preserveAspectRatio="none" href="{href}"/>'
        )
        parts.append("    </g>")

    if slide.get("background"):
        bg_ref = str(slide["background"])
        bg_lp = _resolve(assets_dir, bg_ref)
        if not bg_lp.is_file():
            _die(f"background not found: {bg_lp}")
        _emit_svg_img(bg_lp, bg_ref, "background", 0.0, 0.0, float(w), float(h), role="background")

    for l_idx, layer_item in enumerate(slide.get("layers", []) or [], 1):
        l_ref = str(layer_item.get("file")) if isinstance(layer_item, dict) else str(layer_item)
        if not l_ref:
            continue
        l_lp = _resolve(assets_dir, l_ref)
        if not l_lp.is_file():
            _die(f"layers[{l_idx}] not found: {l_lp}")
        if isinstance(layer_item, dict) and all(k in layer_item for k in ("x", "y", "w", "h")):
            ix = _px_coord(deck, layer_item, "x", float(w))
            iy = _px_coord(deck, layer_item, "y", float(h))
            iw = _px_coord(deck, layer_item, "w", float(w))
            ih = _px_coord(deck, layer_item, "h", float(h))
        else:
            ix, iy, iw, ih = 0.0, 0.0, float(w), float(h)
        lid = (
            str(layer_item.get("id") or layer_item.get("name") or f"layer-{l_idx:02d}")
            if isinstance(layer_item, dict)
            else f"layer-{l_idx:02d}"
        )
        lop = float(layer_item.get("opacity", 1.0)) if isinstance(layer_item, dict) else 1.0
        lrole = str(layer_item.get("role", "foreground")) if isinstance(layer_item, dict) else "foreground"
        _emit_svg_img(l_lp, l_ref, lid, ix, iy, iw, ih, opacity=lop, role=lrole)

    if slide.get("frame"):
        fr_ref = str(slide["frame"])
        fr_lp = _resolve(assets_dir, fr_ref)
        if not fr_lp.is_file():
            _die(f"frame not found: {fr_lp}")
        _emit_svg_img(fr_lp, fr_ref, "frame", 0.0, 0.0, float(w), float(h), role="frame")
    parts.append("  </g>")
    parts.append("  <g id=\"text-layers\">")

    anchor_map = {"left": "start", "center": "middle", "right": "end", "justify": "start"}

    for idx, tx in enumerate(slide.get("texts", []), 1):
        bx = _px_coord(deck, tx, "x", float(w))
        by = _px_coord(deck, tx, "y", float(h))
        bw = _px_coord(deck, tx, "w", float(w))
        bh = _px_coord(deck, tx, "h", float(h))

        size_px = _font_size_px(tx, float(h), sh_in)
        bold = bool(tx.get("bold", False))
        italic = bool(tx.get("italic", False))
        color = _hex_color(tx.get("color", "#111111"))
        opacity = max(0.0, min(1.0, float(tx.get("opacity", 1.0))))
        align = str(tx.get("align", "left")).lower()
        valign = str(tx.get("valign", "top")).lower()
        font_family = _font_stack(str(tx.get("font") or "Helvetica Neue"))
        rotated = bool(tx.get("rotated", False))

        anchor = anchor_map.get(align, "start")
        if align == "center":
            tx_x = bx + bw / 2.0
        elif align == "right":
            tx_x = bx + bw
        else:
            tx_x = bx

        if valign in ("middle", "center"):
            tx_y = by + bh / 2.0
            dom_base = "central"
        elif valign == "bottom":
            tx_y = by + bh
            dom_base = "text-after-edge"
        else:
            tx_y = by
            dom_base = "text-before-edge"

        attrs = [
            f'id="text-{idx}"',
            f'x="{tx_x:.2f}"',
            f'y="{tx_y:.2f}"',
            f'font-family="{_xml_escape(font_family, {chr(34): "&quot;"})}"',
            f'font-size="{size_px:.2f}"',
            f'fill="{color}"',
            f'text-anchor="{anchor}"',
            f'dominant-baseline="{dom_base}"',
        ]
        if bold:
            attrs.append('font-weight="700"')
        if italic:
            attrs.append('font-style="italic"')
        if opacity < 0.999:
            attrs.append(f'fill-opacity="{opacity:.3f}"')
        if rotated:
            cx = bx + bw / 2.0
            cy = by + bh / 2.0
            attrs.append(f'transform="rotate(-90 {cx:.2f} {cy:.2f})"')

        runs = tx.get("runs")
        if runs:
            spans: list[str] = []
            for rinfo in runs:
                rtext = _xml_escape(str(rinfo.get("text", "")))
                sub = bool(rinfo.get("subscript", tx.get("subscript", False)))
                sup = bool(rinfo.get("superscript", tx.get("superscript", False)))
                rsize = _font_size_px(rinfo, float(h), sh_in, default=size_px)
                if (sub or sup) and not _size_was_explicit(rinfo):
                    rsize *= 0.65
                s_attrs: list[str] = []
                if abs(rsize - size_px) > 0.05:
                    s_attrs.append(f'font-size="{rsize:.2f}"')
                if bool(rinfo.get("bold", bold)) != bold:
                    s_attrs.append(f'font-weight="{"700" if rinfo.get("bold") else "400"}"')
                if bool(rinfo.get("italic", italic)) != italic:
                    s_attrs.append(f'font-style="{"italic" if rinfo.get("italic") else "normal"}"')
                rcolor = _hex_color(rinfo.get("color", color), default=color)
                if rcolor != color:
                    s_attrs.append(f'fill="{rcolor}"')
                if sup:
                    s_attrs.append('baseline-shift="super"')
                elif sub:
                    s_attrs.append('baseline-shift="sub"')
                attr_str = (" " + " ".join(s_attrs)) if s_attrs else ""
                spans.append(f"<tspan{attr_str}>{rtext}</tspan>")
            parts.append(f'    <text {" ".join(attrs)}>{"".join(spans)}</text>')
        else:
            raw_text = str(tx.get("text", ""))
            lines = raw_text.split("\n")
            if len(lines) == 1:
                parts.append(f'    <text {" ".join(attrs)}>{_xml_escape(lines[0])}</text>')
            else:
                line_h = size_px * 1.25
                start_offset = -0.5 * (len(lines) - 1) * line_h if valign in ("middle", "center") else 0.0
                spans = []
                for li, line in enumerate(lines):
                    dy = start_offset if li == 0 else line_h
                    spans.append(f'<tspan x="{tx_x:.2f}" dy="{dy:.2f}">{_xml_escape(line)}</tspan>')
                parts.append(f'    <text {" ".join(attrs)}>{"".join(spans)}</text>')

    parts.append("  </g>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def convert_svg_to_pdf(svg_path: Path, pdf_path: Path) -> str:
    """Convert SVG to vector-text PDF using rsvg-convert, inkscape, or cairosvg."""

    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    rsvg = _find_bin("rsvg-convert")
    if rsvg:
        proc = subprocess.run(
            [rsvg, "-f", "pdf", "-o", str(pdf_path), str(svg_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and pdf_path.is_file():
            return "rsvg-convert"

    inkscape = _find_bin("inkscape")
    if inkscape:
        proc = subprocess.run(
            [inkscape, str(svg_path), "--export-type=pdf", f"--export-filename={pdf_path}"],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0 and pdf_path.is_file():
            return "inkscape"

    try:
        import cairosvg  # type: ignore

        cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
        if pdf_path.is_file():
            return "cairosvg"
    except ImportError:
        pass

    raise RuntimeError(
        "No SVG-to-PDF converter found (tried rsvg-convert, inkscape, cairosvg). "
        "Install one with `brew install librsvg` or `pip install cairosvg`."
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("layout", type=Path, help="layout.json / deck.json path")
    ap.add_argument("out", type=Path, help="Output .svg path (multi-slide writes <stem>_01.svg ...)")
    ap.add_argument("--out-pdf", type=Path, default=None, help="Optional vector-text .pdf export path")
    ap.add_argument("--link-images", action="store_true", help="Reference images by path instead of Base64 embedding")
    args = ap.parse_args(argv)

    if not args.layout.is_file():
        _die(f"layout file not found: {args.layout}")

    deck = _load_deck(args.layout)
    slides = deck.get("slides") or []
    if not slides:
        _die("layout contains no slides")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for idx, sl in enumerate(slides, 1):
        svg_str = build_slide_svg(deck, sl, embed_images=not args.link_images)
        if len(slides) == 1:
            target = args.out
        else:
            target = args.out.with_name(f"{args.out.stem}_{idx:02d}{args.out.suffix}")
        target.write_text(svg_str, encoding="utf-8")
        written.append(target)
        print(f"Wrote {target}")

    if args.out_pdf is not None:
        if len(written) != 1:
            _die("--out-pdf currently supports single-slide layouts")
        try:
            tool = convert_svg_to_pdf(written[0], args.out_pdf)
            print(f"Wrote {args.out_pdf} (via {tool})")
        except RuntimeError as exc:
            _die(str(exc))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
