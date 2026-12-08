#!/usr/bin/env python3
"""Compose an editable .pptx from one complete frame and real text boxes.

Reads one layout file describing every slide as stacked layers (back to front):
  background (full-bleed) -> one whole-frame PNG -> text boxes
and writes a PowerPoint file where text stays editable. The frame is one
picture: cards, arrows, charts, and icons stay inside it. `icons[]` is
rejected. Do not slice a figure into tiles or frame parts and place them back.

A slide with only `background` and no texts is a full-bleed image slide.

Usage:
    python3 scripts/compose_pptx.py deck.json out.pptx
    python3 scripts/compose_pptx.py deck.json out.pptx --preview-dir out/preview

Layout schema: see references/layers.md. Quick form:
{
  "slide_width_in": 13.333, "slide_height_in": 7.5,
  "units": "fraction",            // "fraction" (of slide W/H) or "px"
  "ref_width": 2048, "ref_height": 1152,   // source image size; required for source_bbox/size_px QA
  "assets_dir": ".",              // base dir for relative file paths
  "slides": [
    {
      "background": "01-bg.png",
      "frame": "frame.png",
      "texts": [{"text":"标题","x":0.08,"y":0.05,"w":0.6,"h":0.12,
                 "size_ratio":0.074,"color":"#1A1A1A","bold":true,"align":"left","valign":"top",
                 "font":"Microsoft YaHei"}]
    }
  ]
}
A single-slide dict (without "slides") is also accepted.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

EMU_PER_INCH = 914400
EXTRA_BIN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")


def _find_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for directory in EXTRA_BIN_DIRS:
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _die(msg: str, code: int = 2):
    print(f"Error: {msg}", file=sys.stderr)
    raise SystemExit(code)


def _installed_families():
    fc_list = _find_bin("fc-list")
    if fc_list:
        try:
            raw = subprocess.check_output([fc_list, ":", "family"], text=True, errors="replace")
            fams = set()
            for line in raw.splitlines():
                for part in line.split(","):
                    part = part.strip()
                    if part:
                        fams.add(part.lower())
            if fams:
                return fams
        except (OSError, subprocess.CalledProcessError):
            pass
    try:
        import importlib.util

        pf_path = Path(__file__).resolve().parent / "pick_font.py"
        if pf_path.is_file():
            spec = importlib.util.spec_from_file_location("_pick_font_helper", pf_path)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                scanned = mod.scan_system_font_families()
                if scanned:
                    return {name.lower() for name in scanned}
    except Exception:
        pass
    return None


def _strip_theme_effects(shape):
    """Drop the theme style that puts a shadow on every new shape."""
    from lxml import etree

    sp = shape._element
    ns_p = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    ns_a = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
    style = sp.find(f"{ns_p}style")
    if style is not None:
        sp.remove(style)
    sp_pr = sp.find(f"{ns_p}spPr")
    if sp_pr is not None and sp_pr.find(f"{ns_a}effectLst") is None:
        etree.SubElement(sp_pr, f"{ns_a}effectLst")


def _match_font(family: str | None) -> str | None:
    if not family:
        return None
    fc_match = _find_bin("fc-match")
    if not fc_match:
        return None
    try:
        out = subprocess.check_output([fc_match, "-f", "%{file}", family], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return out or None


def _load_deck(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if "slides" not in data:
        # Treat the whole object as a single slide; lift deck-level keys out.
        slide_keys = {"background", "frame", "layers", "shapes", "icons", "texts"}
        slide = {k: data[k] for k in slide_keys if k in data}
        deck = {k: v for k, v in data.items() if k not in slide_keys}
        deck["slides"] = [slide]
        data = deck
    # Academic figures keep the source pixel aspect. 1 px = 1/96 in.
    if "slide_width_in" not in data and data.get("ref_width") and data.get("ref_height"):
        data["slide_width_in"] = float(data["ref_width"]) / 96.0
        data["slide_height_in"] = float(data["ref_height"]) / 96.0
    data.setdefault("slide_width_in", 13.333)
    data.setdefault("slide_height_in", 7.5)
    data.setdefault("units", "fraction")
    data.setdefault("assets_dir", str(path.parent))
    return data


def _resolve(assets_dir: Path, file: str) -> Path:
    p = Path(file)
    return p if p.is_absolute() else (assets_dir / p)


def _frac(deck, item, key_xy, axis, ref):
    """Return a 0..1 fraction for x/y/w/h given the deck's unit system."""
    val = item[key_xy]
    if deck["units"] == "px":
        return val / ref
    return val


def _text_size_pt(item, sh_pt: float, ref_h: float, default=None) -> float:
    """Return text size in points.

    Preferred field is size_ratio/size_pct: source text height as a
    fraction/percent of the source image height. This scales cleanly to any PPT
    slide height. Legacy size_px and absolute size(pt) remain supported.
    """
    if item.get("size") is not None:
        return float(item["size"])
    if item.get("size_ratio") is not None:
        return float(item["size_ratio"]) * sh_pt
    if item.get("size_pct") is not None:
        return float(item["size_pct"]) / 100.0 * sh_pt
    if item.get("size_px") is not None and ref_h:
        return float(item["size_px"]) * sh_pt / ref_h
    return float(default) if default is not None else 18.0


def _set_run_fonts(run, name: str):
    """Set latin + east-asian + complex-script typeface so CJK renders correctly."""
    from pptx.oxml.ns import qn
    run.font.name = name
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set("typeface", name)


def _set_run_script(run, subscript=False, superscript=False, scale_size=False):
    """Set DrawingML baseline. This python-pptx build has no Font.subscript.

    Baseline is a percentage of the font size in thousandths of a percent.
    When the run did not set its own size, also shrink it so the glyph reads
    as a subscript or superscript rather than a full-size shifted letter.
    """
    rpr = run._r.get_or_add_rPr()
    if superscript:
        rpr.set("baseline", "30000")
    elif subscript:
        rpr.set("baseline", "-25000")
    elif "baseline" in rpr.attrib:
        del rpr.attrib["baseline"]
    if scale_size and (subscript or superscript) and run.font.size is not None:
        from pptx.util import Pt

        run.font.size = Pt(run.font.size.pt * 0.65)


def _script_flags(info: dict, parent: dict | None = None) -> tuple[bool, bool]:
    parent = parent or {}
    return (
        bool(info.get("subscript", parent.get("subscript", False))),
        bool(info.get("superscript", parent.get("superscript", False))),
    )


def _size_was_explicit(info: dict) -> bool:
    return any(info.get(key) is not None for key in ("size", "size_ratio", "size_pct", "size_px"))


def _reject_tiled_icons(deck) -> None:
    """One frame plus text. Cut-out tiles are not placed back onto the slide."""
    for idx, slide in enumerate(deck.get("slides") or [], 1):
        if slide.get("icons"):
            _die(
                f"slide {idx}: icons[] is removed. Do not slice a figure into tiles "
                "or frame parts and place them back. Draw cards, arrows, and icons "
                "inside the single frame image, and put lettering in texts[]."
            )


def _set_run_alpha(run, opacity: float):
    """Set text color alpha for lightly visible GPT-vision text overlays."""
    from pptx.oxml.ns import qn
    opacity = max(0.0, min(1.0, float(opacity)))
    rpr = run._r.get_or_add_rPr()
    solid = rpr.find(qn("a:solidFill"))
    if solid is None:
        return
    srgb = solid.find(qn("a:srgbClr"))
    if srgb is None:
        return
    for old in srgb.findall(qn("a:alpha")):
        srgb.remove(old)
    alpha = srgb.makeelement(qn("a:alpha"), {"val": str(int(opacity * 100000))})
    srgb.append(alpha)


def _hex_to_rgb(value: str):
    from pptx.dml.color import RGBColor
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) != 6:
        return RGBColor(0x11, 0x11, 0x11)
    return RGBColor(int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


def _hex_to_tuple(value: str):
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) != 6:
        return (17, 17, 17)
    return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


def _hex_to_rgba(value: str, opacity: float = 1.0):
    r, g, b = _hex_to_tuple(value)
    return (r, g, b, int(max(0.0, min(1.0, float(opacity))) * 255))


def _set_fill_alpha(shape, opacity: float):
    """Add an <a:alpha> to a shape's solid fill so cards can be translucent."""
    from pptx.oxml.ns import qn
    spPr = shape._element.spPr
    solid = spPr.find(qn("a:solidFill"))
    if solid is None:
        return
    srgb = solid.find(qn("a:srgbClr"))
    if srgb is None:
        return
    for old in srgb.findall(qn("a:alpha")):
        srgb.remove(old)
    alpha = srgb.makeelement(qn("a:alpha"), {"val": str(int(max(0.0, min(1.0, opacity)) * 100000))})
    srgb.append(alpha)


def _add_outer_shadow(shape, blur_pt=6.0, dist_pt=3.0, alpha=0.35):
    """Best-effort soft drop shadow for card-like shapes."""
    from pptx.oxml.ns import qn
    from pptx.util import Pt
    spPr = shape._element.spPr
    for old in spPr.findall(qn("a:effectLst")):
        spPr.remove(old)
    eff = spPr.makeelement(qn("a:effectLst"), {})
    sh = eff.makeelement(qn("a:outerShdw"), {
        "blurRad": str(int(Pt(blur_pt))), "dist": str(int(Pt(dist_pt))),
        "dir": "5400000", "rotWithShape": "0"})
    clr = sh.makeelement(qn("a:srgbClr"), {"val": "000000"})
    a = clr.makeelement(qn("a:alpha"), {"val": str(int(alpha * 100000))})
    clr.append(a)
    sh.append(clr)
    eff.append(sh)
    spPr.append(eff)


def _hex6(value: str) -> str:
    v = str(value).strip().lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in v):
        return "111111"
    return v.upper()


def _build_pptx_stdlib(deck, out_path: Path) -> None:
    """Zero-dependency OpenXML .pptx writer for image-layer + editable text-box decks."""

    assets_dir = Path(deck["assets_dir"])
    sw_in = float(deck["slide_width_in"])
    sh_in = float(deck["slide_height_in"])
    sw_emu = int(round(sw_in * EMU_PER_INCH))
    sh_emu = int(round(sh_in * EMU_PER_INCH))
    ref_w = float(deck.get("ref_width") or 0)
    ref_h = float(deck.get("ref_height") or 0)
    sh_pt = sh_in * 72.0

    algn_map = {"left": "l", "center": "ctr", "right": "r", "justify": "just"}
    anchor_map = {"top": "t", "middle": "ctr", "center": "ctr", "bottom": "b"}

    media_files: list[tuple[str, bytes, str]] = []
    ext_mime: dict[str, str] = {}
    slide_xmls: list[str] = []
    slide_rels_xmls: list[str] = []

    def add_media(path: Path) -> str:
        ext = path.suffix.lower().lstrip(".") or "png"
        if ext == "jpg":
            ext = "jpeg"
        mime = {"png": "image/png", "jpeg": "image/jpeg", "gif": "image/gif"}.get(ext, "image/png")
        ext_mime[ext] = mime
        media_name = f"image{len(media_files) + 1}.{ext}"
        media_files.append((media_name, path.read_bytes(), ext))
        return media_name

    for idx, sl in enumerate(deck["slides"], 1):
        if sl.get("shapes"):
            _die(
                f"slide {idx}: shapes[] requires python-pptx. "
                "Run via `uv run --with pillow,numpy,python-pptx python3 compose_pptx.py ...` "
                "or install python-pptx."
            )

        rels: list[str] = [
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        ]
        sp_parts: list[str] = []
        shape_id = 2

        def _emit_pic_xml(lp: Path, pic_name: str, lx: int, ly: int, lw: int, lh: int, opacity: float = 1.0) -> None:
            nonlocal shape_id
            media_name = add_media(lp)
            rid = f"rId{len(rels) + 1}"
            rels.append(
                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{media_name}"/>'
            )
            esc_name = _xml_escape(pic_name, {'"': "&quot;"})
            alpha_mod = (
                f'<a:alphaModFix amt="{int(round(max(0.0, min(1.0, opacity)) * 100000))}"/>'
                if opacity < 0.999
                else ""
            )
            sp_parts.append(
                f'<p:pic>'
                f'<p:nvPicPr><p:cNvPr id="{shape_id}" name="{esc_name}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
                f'<p:blipFill><a:blip r:embed="{rid}">{alpha_mod}</a:blip><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
                f'<p:spPr><a:xfrm><a:off x="{lx}" y="{ly}"/><a:ext cx="{lw}" cy="{lh}"/></a:xfrm>'
                f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:effectLst/></p:spPr>'
                f'</p:pic>'
            )
            shape_id += 1

        if sl.get("background"):
            bg_lp = _resolve(assets_dir, sl["background"])
            if not bg_lp.exists():
                _die(f"slide {idx}: background not found: {bg_lp}")
            _emit_pic_xml(bg_lp, "background", 0, 0, sw_emu, sh_emu)

        for l_idx, layer_item in enumerate(sl.get("layers", []) or [], 1):
            l_file = layer_item.get("file") if isinstance(layer_item, dict) else str(layer_item)
            if not l_file:
                continue
            l_lp = _resolve(assets_dir, str(l_file))
            if not l_lp.exists():
                _die(f"slide {idx}: layer[{l_idx}] not found: {l_lp}")
            if isinstance(layer_item, dict) and all(k in layer_item for k in ("x", "y", "w", "h")):
                lfx = _frac(deck, layer_item, "x", "x", ref_w)
                lfy = _frac(deck, layer_item, "y", "y", ref_h)
                lfw = _frac(deck, layer_item, "w", "w", ref_w)
                lfh = _frac(deck, layer_item, "h", "h", ref_h)
                lx = int(round(lfx * sw_emu))
                ly = int(round(lfy * sh_emu))
                lw = max(1, int(round(lfw * sw_emu)))
                lh = max(1, int(round(lfh * sh_emu)))
            else:
                lx, ly, lw, lh = 0, 0, sw_emu, sh_emu
            l_name = (
                str(layer_item.get("name") or layer_item.get("id") or f"layer_{l_idx:02d}")
                if isinstance(layer_item, dict)
                else f"layer_{l_idx:02d}"
            )
            l_op = float(layer_item.get("opacity", 1.0)) if isinstance(layer_item, dict) else 1.0
            _emit_pic_xml(l_lp, l_name, lx, ly, lw, lh, opacity=l_op)

        if sl.get("frame"):
            fr_lp = _resolve(assets_dir, sl["frame"])
            if not fr_lp.exists():
                _die(f"slide {idx}: frame not found: {fr_lp}")
            _emit_pic_xml(fr_lp, "frame", 0, 0, sw_emu, sh_emu)

        for tx in sl.get("texts", []):
            fx = _frac(deck, tx, "x", "x", ref_w)
            fy = _frac(deck, tx, "y", "y", ref_h)
            fw = _frac(deck, tx, "w", "w", ref_w)
            fh = _frac(deck, tx, "h", "h", ref_h)
            left = int(round(fx * sw_emu))
            top = int(round(fy * sh_emu))
            wid = max(1, int(round(fw * sw_emu)))
            hei = max(1, int(round(fh * sh_emu)))
            size_pt = _text_size_pt(tx, sh_pt, ref_h)
            bold = bool(tx.get("bold", False))
            italic = bool(tx.get("italic", False))
            color = _hex6(tx.get("color", "#111111"))
            opacity = max(0.0, min(1.0, float(tx.get("opacity", 1.0))))
            font_name = str(tx.get("font") or "Helvetica Neue")
            algn = algn_map.get(tx.get("align", "left"), "l")
            anchor = anchor_map.get(tx.get("valign", "top"), "t")

            def _run_xml(text_val: str, r_pt: float, r_bold: bool, r_italic: bool,
                         r_color: str, r_opacity: float, r_font: str,
                         sub: bool = False, sup: bool = False) -> str:
                sz = max(100, int(round(r_pt * 100)))
                attrs = [f'lang="en-US"', f'sz="{sz}"', f'b="{"1" if r_bold else "0"}"', f'i="{"1" if r_italic else "0"}"']
                if sup:
                    attrs.append('baseline="30000"')
                elif sub:
                    attrs.append('baseline="-25000"')
                alpha_xml = f'<a:alpha val="{int(round(r_opacity * 100000))}"/>' if r_opacity < 0.999 else ""
                ef = _xml_escape(r_font, {'"': "&quot;"})
                et = _xml_escape(text_val)
                return (
                    f'<a:r><a:rPr {" ".join(attrs)}>'
                    f'<a:solidFill><a:srgbClr val="{r_color}">{alpha_xml}</a:srgbClr></a:solidFill>'
                    f'<a:latin typeface="{ef}"/><a:ea typeface="{ef}"/><a:cs typeface="{ef}"/>'
                    f'</a:rPr><a:t>{et}</a:t></a:r>'
                )

            para_xmls: list[str] = []
            runs = tx.get("runs")
            if runs:
                r_parts: list[str] = []
                for rinfo in runs:
                    sub, sup = _script_flags(rinfo, tx)
                    rpt = _text_size_pt(rinfo, sh_pt, ref_h, default=size_pt)
                    if (sub or sup) and not _size_was_explicit(rinfo):
                        rpt = rpt * 0.65
                    r_parts.append(
                        _run_xml(
                            str(rinfo.get("text", "")),
                            rpt,
                            bool(rinfo.get("bold", bold)),
                            bool(rinfo.get("italic", italic)),
                            _hex6(rinfo.get("color", color)),
                            max(0.0, min(1.0, float(rinfo.get("opacity", opacity)))),
                            str(rinfo.get("font") or font_name),
                            sub=sub,
                            sup=sup,
                        )
                    )
                para_xmls.append(f'<a:p><a:pPr algn="{algn}"/>{"".join(r_parts)}</a:p>')
            else:
                sub, sup = _script_flags(tx)
                rpt = size_pt * 0.65 if (sub or sup) and not _size_was_explicit(tx) else size_pt
                for line in str(tx.get("text", "")).split("\n"):
                    para_xmls.append(
                        f'<a:p><a:pPr algn="{algn}"/>'
                        f'{_run_xml(line, rpt, bold, italic, color, opacity, font_name, sub=sub, sup=sup)}'
                        f'</a:p>'
                    )

            vert_attr = ' vert="vert270"' if tx.get("rotated") else ""
            sp_parts.append(
                f'<p:sp>'
                f'<p:nvSpPr><p:cNvPr id="{shape_id}" name="TextBox {shape_id}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
                f'<p:spPr><a:xfrm><a:off x="{left}" y="{top}"/><a:ext cx="{wid}" cy="{hei}"/></a:xfrm>'
                f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:effectLst/></p:spPr>'
                f'<p:txBody><a:bodyPr wrap="square"{vert_attr} lIns="0" tIns="0" rIns="0" bIns="0" anchor="{anchor}"/>'
                f'<a:lstStyle/>{"".join(para_xmls)}</p:txBody>'
                f'</p:sp>'
            )
            shape_id += 1

        slide_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:cSld><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(sp_parts)}'
            '</p:spTree></p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            '</p:sld>'
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'{"".join(rels)}'
            '</Relationships>'
        )
        slide_xmls.append(slide_xml)
        slide_rels_xmls.append(rels_xml)

    # Assemble minimal valid OpenXML package
    defaults = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
    ]
    for ext, mime in sorted(ext_mime.items()):
        defaults.append(f'<Default Extension="{ext}" ContentType="{mime}"/>')

    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>',
    ]
    pres_rels = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    sld_id_lst = []
    for i in range(1, len(slide_xmls) + 1):
        overrides.append(
            f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        )
        rid = f"rId{i + 1}"
        pres_rels.append(
            f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        )
        sld_id_lst.append(f'<p:sldId id="{255 + i}" r:id="{rid}"/>')

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        f'{"".join(defaults)}{"".join(overrides)}</Types>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
        '</Relationships>'
    )
    presentation_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst>{"".join(sld_id_lst)}</p:sldIdLst>'
        f'<p:sldSz cx="{sw_emu}" cy="{sh_emu}"/>'
        f'<p:notesSz cx="{sh_emu}" cy="{sw_emu}"/>'
        '</p:presentation>'
    )
    presentation_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(pres_rels)}</Relationships>'
    )
    slide_master_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld>'
        '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>'
        '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
        '</p:sldMaster>'
    )
    slide_master_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
        '</Relationships>'
    )
    slide_layout_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">'
        '<p:cSld name="Blank"><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>'
    )
    slide_layout_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
        '</Relationships>'
    )
    theme_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office Theme">'
        '<a:themeElements><a:clrScheme name="Office">'
        '<a:dk1><a:srgbClr val="000000"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>'
        '<a:dk2><a:srgbClr val="1F497D"/></a:dk2><a:lt2><a:srgbClr val="EEECE1"/></a:lt2>'
        '<a:accent1><a:srgbClr val="4F81BD"/></a:accent1><a:accent2><a:srgbClr val="C0504D"/></a:accent2>'
        '<a:accent3><a:srgbClr val="9BBB59"/></a:accent3><a:accent4><a:srgbClr val="8064A2"/></a:accent4>'
        '<a:accent5><a:srgbClr val="4BACC6"/></a:accent5><a:accent6><a:srgbClr val="F79646"/></a:accent6>'
        '<a:hlink><a:srgbClr val="0000FF"/></a:hlink><a:folHlink><a:srgbClr val="800080"/></a:folHlink>'
        '</a:clrScheme><a:fontScheme name="Office">'
        '<a:majorFont><a:latin typeface="Helvetica Neue"/><a:ea typeface="PingFang SC"/><a:cs typeface=""/></a:majorFont>'
        '<a:minorFont><a:latin typeface="Helvetica Neue"/><a:ea typeface="PingFang SC"/><a:cs typeface=""/></a:minorFont>'
        '</a:fontScheme><a:fmtScheme name="Office">'
        '<a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
        '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
        '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
        '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
        '</a:fmtScheme></a:themeElements></a:theme>'
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("ppt/presentation.xml", presentation_xml)
        zf.writestr("ppt/_rels/presentation.xml.rels", presentation_rels)
        zf.writestr("ppt/slideMasters/slideMaster1.xml", slide_master_xml)
        zf.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", slide_master_rels)
        zf.writestr("ppt/slideLayouts/slideLayout1.xml", slide_layout_xml)
        zf.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", slide_layout_rels)
        zf.writestr("ppt/theme/theme1.xml", theme_xml)
        for i, (s_xml, r_xml) in enumerate(zip(slide_xmls, slide_rels_xmls), 1):
            zf.writestr(f"ppt/slides/slide{i}.xml", s_xml)
            zf.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", r_xml)
        for media_name, data, _ext in media_files:
            zf.writestr(f"ppt/media/{media_name}", data)
    print(f"Wrote {out_path}  ({len(deck['slides'])} slides, stdlib OpenXML writer)")


def build_pptx(deck, out_path: Path):
    _reject_tiled_icons(deck)
    try:
        from pptx import Presentation
        from pptx.util import Emu, Pt
        from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
        from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
    except ImportError:
        _build_pptx_stdlib(deck, out_path)
        return

    shape_map = {"rect": MSO_SHAPE.RECTANGLE, "rounded_rect": MSO_SHAPE.ROUNDED_RECTANGLE,
                 "oval": MSO_SHAPE.OVAL, "ellipse": MSO_SHAPE.OVAL,
                 "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE, "chevron": MSO_SHAPE.CHEVRON,
                 "right_arrow": MSO_SHAPE.RIGHT_ARROW, "left_arrow": MSO_SHAPE.LEFT_ARROW,
                 "up_arrow": MSO_SHAPE.UP_ARROW, "down_arrow": MSO_SHAPE.DOWN_ARROW,
                 "pentagon": MSO_SHAPE.REGULAR_PENTAGON, "hexagon": MSO_SHAPE.HEXAGON,
                 "parallelogram": MSO_SHAPE.PARALLELOGRAM, "trapezoid": MSO_SHAPE.TRAPEZOID,
                 "diamond": MSO_SHAPE.DIAMOND}

    assets_dir = Path(deck["assets_dir"])
    sw_in = float(deck["slide_width_in"])
    sh_in = float(deck["slide_height_in"])
    sw_emu = int(round(sw_in * EMU_PER_INCH))
    sh_emu = int(round(sh_in * EMU_PER_INCH))
    ref_w = float(deck.get("ref_width") or 0)
    ref_h = float(deck.get("ref_height") or 0)
    sh_pt = sh_in * 72.0
    families = _installed_families()

    prs = Presentation()
    prs.slide_width = Emu(sw_emu)
    prs.slide_height = Emu(sh_emu)
    blank = prs.slide_layouts[6]

    align_map = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                 "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
    anchor_map = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE,
                  "center": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}

    for idx, sl in enumerate(deck["slides"], 1):
        slide = prs.slides.add_slide(blank)

        bg = sl.get("background")
        if bg:
            bg_path = _resolve(assets_dir, bg)
            if not bg_path.exists():
                _die(f"slide {idx}: background not found: {bg_path}")
            pic_bg = slide.shapes.add_picture(str(bg_path), 0, 0, width=Emu(sw_emu), height=Emu(sh_emu))
            pic_bg.name = "background"

        for l_idx, layer_item in enumerate(sl.get("layers", []) or [], 1):
            l_file = layer_item.get("file") if isinstance(layer_item, dict) else str(layer_item)
            if not l_file:
                continue
            l_lp = _resolve(assets_dir, str(l_file))
            if not l_lp.exists():
                _die(f"slide {idx}: layer[{l_idx}] not found: {l_lp}")
            if isinstance(layer_item, dict) and all(k in layer_item for k in ("x", "y", "w", "h")):
                lfx = _frac(deck, layer_item, "x", "x", ref_w)
                lfy = _frac(deck, layer_item, "y", "y", ref_h)
                lfw = _frac(deck, layer_item, "w", "w", ref_w)
                lfh = _frac(deck, layer_item, "h", "h", ref_h)
                lx, ly = Emu(int(round(lfx * sw_emu))), Emu(int(round(lfy * sh_emu)))
                lw, lh = Emu(max(1, int(round(lfw * sw_emu)))), Emu(max(1, int(round(lfh * sh_emu))))
            else:
                lx, ly, lw, lh = 0, 0, Emu(sw_emu), Emu(sh_emu)
            pic_l = slide.shapes.add_picture(str(l_lp), lx, ly, width=lw, height=lh)
            pic_l.name = (
                str(layer_item.get("name") or layer_item.get("id") or f"layer_{l_idx:02d}")
                if isinstance(layer_item, dict)
                else f"layer_{l_idx:02d}"
            )

        frame = sl.get("frame")
        if frame:
            fr_path = _resolve(assets_dir, frame)
            if not fr_path.exists():
                _die(f"slide {idx}: frame not found: {fr_path}")
            pic_fr = slide.shapes.add_picture(str(fr_path), 0, 0, width=Emu(sw_emu), height=Emu(sh_emu))
            pic_fr.name = "frame"

        for shp in sl.get("shapes", []):
            fx = _frac(deck, shp, "x", "x", ref_w)
            fy = _frac(deck, shp, "y", "y", ref_h)
            fw = _frac(deck, shp, "w", "w", ref_w)
            fh = _frac(deck, shp, "h", "h", ref_h)
            left, top = Emu(int(fx * sw_emu)), Emu(int(fy * sh_emu))
            wid, hei = Emu(int(fw * sw_emu)), Emu(int(fh * sh_emu))
            stype = shp.get("type", "rounded_rect")

            if stype == "line":
                conn = slide.shapes.add_connector(
                    MSO_CONNECTOR.STRAIGHT, left, top, Emu(int((fx + fw) * sw_emu)),
                    Emu(int((fy + fh) * sh_emu)))
                conn.line.color.rgb = _hex_to_rgb(shp.get("line", shp.get("fill", "#FFFFFF")))
                conn.line.width = Pt(float(shp.get("line_width", 1.5)))
                continue

            shape = slide.shapes.add_shape(shape_map.get(stype, MSO_SHAPE.ROUNDED_RECTANGLE),
                                           left, top, wid, hei)
            if stype == "rounded_rect" and "radius" in shp:
                try:
                    shape.adjustments[0] = float(shp["radius"])
                except Exception:
                    pass

            if shp.get("fill"):
                shape.fill.solid()
                shape.fill.fore_color.rgb = _hex_to_rgb(shp["fill"])
                if shp.get("opacity") is not None:
                    _set_fill_alpha(shape, float(shp["opacity"]))
            else:
                shape.fill.background()

            if shp.get("line"):
                shape.line.color.rgb = _hex_to_rgb(shp["line"])
                shape.line.width = Pt(float(shp.get("line_width", 1.0)))
            else:
                shape.line.fill.background()

            if shp.get("shadow"):
                _add_outer_shadow(shape)
            else:
                shape.shadow.inherit = False

            if shp.get("rotation"):
                shape.rotation = float(shp["rotation"])

        for tx in sl.get("texts", []):
            fx = _frac(deck, tx, "x", "x", ref_w)
            fy = _frac(deck, tx, "y", "y", ref_h)
            fw = _frac(deck, tx, "w", "w", ref_w)
            fh = _frac(deck, tx, "h", "h", ref_h)
            box = slide.shapes.add_textbox(
                Emu(int(fx * sw_emu)), Emu(int(fy * sh_emu)),
                Emu(int(fw * sw_emu)), Emu(int(fh * sh_emu)))
            tf = box.text_frame
            # Breaks are already in the text. Wrapping again shifts academic labels.
            tf.word_wrap = bool(tx.get("wrap", False))
            tf.auto_size = None
            tf.vertical_anchor = anchor_map.get(tx.get("valign", "top"), MSO_ANCHOR.TOP)
            if tx.get("rotated"):
                tf._bodyPr.set("vert", "vert270")
            # PowerPoint text boxes have non-zero default internal margins. The
            # layout bbox already represents the visual text box measured on the
            # source image, so default margins create systematic placement drift.
            tf.margin_left = Pt(float(tx.get("margin_left", 0)))
            tf.margin_right = Pt(float(tx.get("margin_right", 0)))
            tf.margin_top = Pt(float(tx.get("margin_top", 0)))
            tf.margin_bottom = Pt(float(tx.get("margin_bottom", 0)))

            size_pt = _text_size_pt(tx, sh_pt, ref_h)

            color = _hex_to_rgb(tx.get("color", "#111111"))
            font = tx.get("font")
            if not isinstance(font, str) or not font.strip():
                _die(f"slide {idx}: text is missing font")
            if families is not None and font.lower() not in families:
                _die(f"slide {idx}: font is not installed: {font}")
            _strip_theme_effects(box)
            bold = bool(tx.get("bold", False))
            italic = bool(tx.get("italic", False))
            align = align_map.get(tx.get("align", "left"), PP_ALIGN.LEFT)
            line_spacing = tx.get("line_spacing")
            opacity = float(tx.get("opacity", 1.0))
            if tx.get("name"):
                box.name = str(tx["name"])

            runs = tx.get("runs")
            if runs:
                para = tf.paragraphs[0]
                para.alignment = align
                if line_spacing:
                    para.line_spacing = float(line_spacing)
                for rinfo in runs:
                    run = para.add_run()
                    run.text = str(rinfo.get("text", ""))
                    sub, sup = _script_flags(rinfo, tx)
                    run.font.size = Pt(_text_size_pt(rinfo, sh_pt, ref_h, default=size_pt))
                    run.font.bold = bool(rinfo.get("bold", bold))
                    run.font.italic = bool(rinfo.get("italic", italic))
                    _set_run_script(run, sub, sup, scale_size=not _size_was_explicit(rinfo))
                    run.font.color.rgb = _hex_to_rgb(rinfo["color"]) if rinfo.get("color") else color
                    _set_run_fonts(run, str(rinfo.get("font", font)))
                    _set_run_alpha(run, float(rinfo.get("opacity", opacity)))
            else:
                lines = str(tx.get("text", "")).split("\n")
                for li, line in enumerate(lines):
                    para = tf.paragraphs[0] if li == 0 else tf.add_paragraph()
                    para.alignment = align
                    if line_spacing:
                        para.line_spacing = float(line_spacing)
                    run = para.add_run()
                    run.text = line
                    sub, sup = _script_flags(tx)
                    run.font.size = Pt(size_pt)
                    run.font.bold = bold
                    run.font.italic = italic
                    _set_run_script(run, sub, sup, scale_size=not _size_was_explicit(tx))
                    run.font.color.rgb = color
                    _set_run_fonts(run, font)
                    _set_run_alpha(run, opacity)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    print(f"Wrote {out_path}  ({len(deck['slides'])} slides)")


# --------------------------- optional PNG preview ---------------------------

def _find_cjk_font(bold=False):
    candidates_bold = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    ]
    candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    pool = candidates_bold + candidates if bold else candidates
    for c in pool:
        if Path(c).exists():
            return c
    return None


def _poly_points(stype, x0, y0, x1, y1):
    """Approximate polygon vertices for preview rendering of non-rect shapes."""
    w, h = x1 - x0, y1 - y0
    if stype == "triangle":
        return [(x0 + w / 2, y0), (x1, y1), (x0, y1)]
    if stype == "diamond":
        return [(x0 + w / 2, y0), (x1, y0 + h / 2), (x0 + w / 2, y1), (x0, y0 + h / 2)]
    if stype == "right_arrow":
        m = h * 0.30
        return [(x0, y0 + m), (x1 - w * 0.4, y0 + m), (x1 - w * 0.4, y0), (x1, y0 + h / 2),
                (x1 - w * 0.4, y1), (x1 - w * 0.4, y1 - m), (x0, y1 - m)]
    if stype == "left_arrow":
        m = h * 0.30
        return [(x1, y0 + m), (x0 + w * 0.4, y0 + m), (x0 + w * 0.4, y0), (x0, y0 + h / 2),
                (x0 + w * 0.4, y1), (x0 + w * 0.4, y1 - m), (x1, y1 - m)]
    if stype == "up_arrow":
        m = w * 0.30
        return [(x0 + m, y1), (x0 + m, y0 + h * 0.4), (x0, y0 + h * 0.4), (x0 + w / 2, y0),
                (x1, y0 + h * 0.4), (x1 - m, y0 + h * 0.4), (x1 - m, y1)]
    if stype == "chevron":
        notch = w * 0.25
        return [(x0, y0), (x1 - notch, y0), (x1, y0 + h / 2), (x1 - notch, y1),
                (x0, y1), (x0 + notch, y0 + h / 2)]
    if stype == "trapezoid":
        inset = w * 0.22
        return [(x0 + inset, y0), (x1 - inset, y0), (x1, y1), (x0, y1)]
    if stype == "parallelogram":
        sk = w * 0.22
        return [(x0 + sk, y0), (x1, y0), (x1 - sk, y1), (x0, y1)]
    if stype == "pentagon":
        import math
        cx, cy, rx, ry = x0 + w / 2, y0 + h / 2, w / 2, h / 2
        return [(cx + rx * math.sin(2 * math.pi * i / 5),
                 cy - ry * math.cos(2 * math.pi * i / 5)) for i in range(5)]
    if stype == "hexagon":
        return [(x0 + w * 0.25, y0), (x0 + w * 0.75, y0), (x1, y0 + h / 2),
                (x0 + w * 0.75, y1), (x0 + w * 0.25, y1), (x0, y0 + h / 2)]
    return None


def _wrap_text(draw, text, font, max_w):
    out = []
    for raw in text.split("\n"):
        if not raw:
            out.append("")
            continue
        line = ""
        for ch in raw:
            trial = line + ch
            w = draw.textlength(trial, font=font)
            if w > max_w and line:
                out.append(line)
                line = ch
            else:
                line = trial
        out.append(line)
    return out


def render_previews(deck, preview_dir: Path):
    _reject_tiled_icons(deck)
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Preview skipped: Pillow not available.", file=sys.stderr)
        return

    assets_dir = Path(deck["assets_dir"])
    sw_in = float(deck["slide_width_in"])
    sh_in = float(deck["slide_height_in"])
    ratio = sw_in / sh_in
    if deck.get("ref_width") and deck.get("ref_height"):
        CW, CH = int(deck["ref_width"]), int(deck["ref_height"])
    else:
        CW = 1600
        CH = int(round(CW / ratio))
    sh_pt = sh_in * 72.0
    ref_w = float(deck.get("ref_width") or CW)
    ref_h = float(deck.get("ref_height") or CH)

    preview_dir.mkdir(parents=True, exist_ok=True)
    regular_path = _find_cjk_font(bold=False)
    bold_path = _find_cjk_font(bold=True)

    for idx, sl in enumerate(deck["slides"], 1):
        canvas = Image.new("RGBA", (CW, CH), (255, 255, 255, 255))
        bg = sl.get("background")
        if bg:
            bp = _resolve(assets_dir, bg)
            if bp.exists():
                with Image.open(bp) as im:
                    canvas.alpha_composite(im.convert("RGBA").resize((CW, CH)), (0, 0))

        for layer_item in sl.get("layers", []) or []:
            l_file = layer_item.get("file") if isinstance(layer_item, dict) else str(layer_item)
            if not l_file:
                continue
            lp = _resolve(assets_dir, str(l_file))
            if lp.exists():
                with Image.open(lp) as im:
                    rgba_im = im.convert("RGBA")
                    if isinstance(layer_item, dict) and all(k in layer_item for k in ("x", "y", "w", "h")):
                        lx = int(round(_frac(deck, layer_item, "x", "x", ref_w) * CW))
                        ly = int(round(_frac(deck, layer_item, "y", "y", ref_h) * CH))
                        lw = max(1, int(round(_frac(deck, layer_item, "w", "w", ref_w) * CW)))
                        lh = max(1, int(round(_frac(deck, layer_item, "h", "h", ref_h) * CH)))
                        canvas.alpha_composite(rgba_im.resize((lw, lh)), (lx, ly))
                    else:
                        canvas.alpha_composite(rgba_im.resize((CW, CH)), (0, 0))

        frame = sl.get("frame")
        if frame:
            fp = _resolve(assets_dir, frame)
            if fp.exists():
                with Image.open(fp) as im:
                    canvas.alpha_composite(im.convert("RGBA").resize((CW, CH)), (0, 0))

        for shp in sl.get("shapes", []):
            fx = _frac(deck, shp, "x", "x", ref_w)
            fy = _frac(deck, shp, "y", "y", ref_h)
            fw = _frac(deck, shp, "w", "w", ref_w)
            fh = _frac(deck, shp, "h", "h", ref_h)
            x0, y0 = int(fx * CW), int(fy * CH)
            x1, y1 = int((fx + fw) * CW), int((fy + fh) * CH)
            overlay = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
            od = ImageDraw.Draw(overlay)
            stype = shp.get("type", "rounded_rect")
            a = int(float(shp.get("opacity", 1.0)) * 255) if shp.get("fill") else 0
            fill = _hex_to_tuple(shp["fill"]) + (a,) if shp.get("fill") else None
            line = _hex_to_tuple(shp["line"]) + (255,) if shp.get("line") else None
            lw = int(round(float(shp.get("line_width", 1.0)) * CH / (sh_in * 72.0)))
            lw = max(1, lw) if line else 0
            poly = _poly_points(stype, x0, y0, x1, y1)
            if stype == "line":
                od.line([x0, y0, x1, y1], fill=line or (255, 255, 255, 255),
                        width=max(1, lw or 2))
            elif stype in ("oval", "ellipse"):
                od.ellipse([x0, y0, x1, y1], fill=fill, outline=line, width=lw)
            elif stype == "rounded_rect":
                rad = int(float(shp.get("radius", 0.12)) * min(x1 - x0, y1 - y0))
                od.rounded_rectangle([x0, y0, x1, y1], radius=max(1, rad), fill=fill,
                                     outline=line, width=lw)
            elif poly is not None:
                od.polygon(poly, fill=fill, outline=line, width=lw)
            else:
                od.rectangle([x0, y0, x1, y1], fill=fill, outline=line, width=lw)
            canvas.alpha_composite(overlay)

        draw = ImageDraw.Draw(canvas)
        for tx in sl.get("texts", []):
            fx = _frac(deck, tx, "x", "x", ref_w)
            fy = _frac(deck, tx, "y", "y", ref_h)
            fw = _frac(deck, tx, "w", "w", ref_w)
            size_pt = _text_size_pt(tx, sh_pt, ref_h)
            px = max(8, int(round(size_pt * CH / sh_pt)))
            bold = bool(tx.get("bold", False))
            fpath = _match_font(tx.get("font")) or (bold_path if bold else regular_path) or regular_path
            try:
                font = ImageFont.truetype(fpath, px) if fpath else ImageFont.load_default()
            except Exception:
                font = ImageFont.load_default()
            color = tx.get("color", "#111111")
            align = tx.get("align", "left")
            valign = tx.get("valign", "top")
            opacity = float(tx.get("opacity", 1.0))
            bx0, by0 = int(fx * CW), int(fy * CH)
            bw, bh = int(fw * CW), int(_frac(deck, tx, "h", "h", ref_h) * CH)
            line_h = int(px * 1.3)
            runs = tx.get("runs")
            if runs:
                segs = []
                total = 0.0
                for rinfo in runs:
                    rb = bool(rinfo.get("bold", bold))
                    rpx = max(8, int(round(_text_size_pt(rinfo, sh_pt, ref_h, default=size_pt) * CH / sh_pt)))
                    rfp = (bold_path if rb else regular_path) or regular_path
                    try:
                        rfont = ImageFont.truetype(rfp, rpx) if rfp else ImageFont.load_default()
                    except Exception:
                        rfont = ImageFont.load_default()
                    rtext = str(rinfo.get("text", ""))
                    w = draw.textlength(rtext, font=rfont)
                    segs.append((rtext, rfont, rinfo.get("color", color),
                                 float(rinfo.get("opacity", opacity)), rb, w))
                    total += w
                cx = bx0 + (bw - total if align == "right" else
                            (bw - total) // 2 if align == "center" else 0)
                cx = max(bx0, cx)
                ty = by0 + (max(0, bh - line_h) if valign == "bottom" else
                            max(0, (bh - line_h) // 2) if valign in ("middle", "center") else 0)
                for rtext, rfont, rcolor, ropacity, rb, w in segs:
                    stroke = 1 if rb and not bold_path else 0
                    fill = _hex_to_rgba(rcolor, ropacity)
                    draw.text((cx, ty), rtext, fill=fill, font=rfont,
                              stroke_width=stroke, stroke_fill=fill)
                    cx += w
            else:
                lines = _wrap_text(draw, str(tx.get("text", "")), font, max(1, bw))
                total_h = line_h * max(1, len(lines))
                ty = by0 + (max(0, bh - total_h) if valign == "bottom" else
                            max(0, (bh - total_h) // 2) if valign in ("middle", "center") else 0)
                stroke = 1 if bold and not bold_path else 0
                for li, line in enumerate(lines):
                    lw_ = draw.textlength(line, font=font)
                    lx = bx0 + (bw - lw_ if align == "right" else
                                (bw - lw_) / 2 if align == "center" else 0)
                    fill = _hex_to_rgba(color, opacity)
                    draw.text((max(bx0, int(lx)), ty + li * line_h), line, fill=fill,
                              font=font, stroke_width=stroke, stroke_fill=fill)

        out = preview_dir / f"slide_{idx:02d}.png"
        canvas.convert("RGB").save(out)
        print(f"Preview: {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("layout", help="deck.json / layout.json path.")
    ap.add_argument("out", help="Output .pptx path.")
    ap.add_argument("--preview-dir", help="If set, also render PNG previews here for QA.")
    args = ap.parse_args()

    lp = Path(args.layout)
    if not lp.exists():
        _die(f"layout file not found: {lp}")
    deck = _load_deck(lp)
    build_pptx(deck, Path(args.out))
    if args.preview_dir:
        render_previews(deck, Path(args.preview_dir))


if __name__ == "__main__":
    main()
