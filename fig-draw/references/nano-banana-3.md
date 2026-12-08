# Nano Banana 3 (`gemini-nano-banana-3`) Production Guide

Reference contract for leveraging Google's **Nano Banana 3** (`gemini-nano-banana-3`, `google-genai >= 3.8.0`) capabilities across `fig-draw` and `fig-pptx`: native RGBA alpha transparency, prompt-driven 3–6 layer decomposition, `task="svg_layering"` editable layered SVGs, bounded binary-mask editing (`BASE_IMAGE` + `MASK`), 14 aspect ratios, named-font + HEX locking, and two-stage `1K/2K → 4K/8K` print upscaling.

## 1. Critical SDK & API Invariants (`google-genai >= 3.8.0`)

`validate_figure_spec.py` and `scripts/nano_banana.py` enforce four hard SDK invariants upfront so requests never fail mid-pipeline with HTTP 400:

1. **Always initialize with `api_version="v1beta"`**: `ImageConfig.background` (`TRANSPARENT`) and `ImageConfig.task` (`svg_layering`, `upscale`) are rejected by default `v1` endpoints with `400 Unknown name "background"`. Always pass `http_options={"api_version": "v1beta"}`.
2. **Transparency requires `.png` or `.svg` output**: Setting `render_config.background = "transparent"` with a `.jpg`/`.jpeg` `output_path` triggers `INVALID_ARGUMENT` in the API and fails `validate_figure_spec.py`. Never pair `background: "transparent"` with `"opaque white canvas (#FFFFFF)"` or `"no transparent background"`.
3. **Custom `WxH` pixel dimensions exclude `aspect_ratio`**: When `render_config.image_size` uses an exact pixel size (e.g. `"2048x1024"`), set `FigureSpec.aspect_ratio` to `"custom"` and omit `aspect_ratio` from `ImageConfig`.
4. **Lossless PNG binary masks matching exact pixel dimensions**: Bounded edits (`reference_type="base_image"` + `reference_type="mask"`) require a lossless `.png` mask with the **exact `(width, height)`** of the base image (`#FFFFFF` white = editable region, `#000000` black = frozen pixels). Lossy JPEG/WebP masks are rejected.

## 2. `FigureSpec@1` `render_config` Schema

```json
{
  "aspect_ratio": "4:1",
  "final_width_mm": 183,
  "render_config": {
    "model": "gemini-nano-banana-3",
    "api_version": "v1beta",
    "task": "generate",
    "background": "transparent",
    "image_size": "2K",
    "upscale_target": "8K",
    "named_font": "Plus Jakarta Sans",
    "layer_targets": [
      "01_background_and_semantic_zones",
      "02_module_cards_and_scientific_vignettes",
      "03_directional_connectors_and_badges",
      "04_isolated_typography_alpha"
    ]
  }
}
```

Supported `aspect_ratio` values (all 14 Nano Banana 3 ratios + `"custom"`):
`1:1`, `16:9`, `9:16`, `4:3`, `3:4`, `3:2`, `2:3`, `21:9`, `4:5` (single-column tall), `5:4`, `4:1` (full-width single-strip pipeline banner), `1:4`, `8:1`, `1:8`, `custom`.

## 3. Five Academic Figure Workflows

### Workflow A — Two-Stage Draft (`1K/2K`) → Audit → `4K/8K` Print Upscale

Never burn `8K` cost (`~$0.34/image`) on unverified `r0` drafts (`1K` is `~$0.0336`, 10x cheaper):

1. Render `r0` (and `r1/r2` repairs if needed) at `image_size: "1K"` or `"2K"`.
2. Complete visual inspection and `RenderAudit@2`.
3. Once `RenderAudit@2` passes, run `task="upscale"` to `4K` (`~533 DPI` at `183 mm`) or `8K` (`~1066 DPI` at `183 mm`, `7680×4320`):

```bash
python3 fig-draw/scripts/nano_banana.py plan-dpi --width-mm 183 --aspect-ratio 16:9 --target-dpi 600
python3 fig-draw/scripts/nano_banana.py compile spec.json --mode upscale --base-image fig1_r1.png --out nb3_upscale.json
```

### Workflow B — Bounded Zero-Drift Repair with Lossless Binary Mask (`BASE_IMAGE` + `MASK`)

Conversational full-image edits still drift ~1–2% of non-target pixels across multi-turn edits. Whenever `RenderAudit@2` finds a localized defect (a misrouted arrow, a garbled formula, or a stray icon) with known `[x, y, w, h]` coordinates:

1. Build a lossless PNG binary mask matching the exact dimensions of the best current render:
   ```bash
   python3 fig-draw/scripts/nano_banana.py mask \
     --base-image fig1_r0.png \
     --box 820,140,260,110 \
     --pad 6 \
     --out fig1_r0_mask.png
   ```
   (Or pass `--from-audit fig1_r0.audit.json` / `--from-layout layout.json --scope review_or_complex`.)
2. Compile or execute `masked_edit` so 100% of black-masked pixels stay frozen:
   ```bash
   python3 fig-draw/scripts/nano_banana.py compile spec.json \
     --mode masked_edit \
     --base-image fig1_r0.png \
     --mask-image fig1_r0_mask.png \
     --edit-instruction "Reconnect the dashed purple arrow cleanly into Evidence Scope."
   ```

### Workflow C — Native Alpha Transparency (`background: "transparent"`)

Use when delivering figures for dark/colored Keynote/Beamer slides, poster overlays, or isolated module stickers:

- Set `render_config.background = "transparent"` and ensure `output_path` ends in `.png`.
- Omit `"opaque white canvas (#FFFFFF)"` and `"no transparent background"` from `prompt` and `negative_constraints`; request crisp anti-aliased RGBA silhouettes with no rectangular backdrop plate.
- Downstream `fig-pptx/scripts/ocr_erase.py` preserves full 4-channel RGBA transparency (erasing inter-card labels over `alpha=0` back to `(0, 0, 0, 0)` instead of opaque rectangles).

### Workflow D — Prompt-Driven 3–6 RGBA Layer Decomposition → Multi-Layer PPTX/SVG

Nano Banana 3 splits a finished figure into 3–6 full-canvas RGBA PNG layers in one call, automatically inpainting the hidden backdrop behind foreground cards, arrows, and text:

1. Compile the decomposition request (`python3 fig-draw/scripts/nano_banana.py compile spec.json --mode decompose_layers`).
2. Feed the returned RGBA layer PNGs (`layer_00.png .. layer_03.png`) directly into `fig-pptx/scripts/nb3_layers.py ingest-layers` to produce a **multi-layer editable `.pptx` and semantic `<g>` `.svg`** where background zones, module cards, and connectors remain independent movable layers underneath native editable text boxes.

### Workflow E — Native Editable Layered SVG (`task: "svg_layering"`)

Best for flat vector styles (`classic-technical`, `pastel-airy-ui`, clean `illustrated-modular`):

1. Set `render_config.task = "svg_layering"` and `.svg` `output_path`.
2. Pass the generated `.svg` through `fig-pptx/scripts/nb3_layers.py ingest-svg --svg raw_nb3.svg --spec spec.json --out-svg clean.svg --out-pptx figure.pptx` to align `<text>` labels against `FigureSpec.visible_text`, normalize named fonts and subscripts, and optionally export a multi-layer `.pptx`.

## 4. Prompt Optimization Rules for Nano Banana 3

- **Named Font & Exact HEX Locking**: Explicitly name one clean installed/standard font family (`Plus Jakarta Sans`, `Nunito`, `Inter`, `Helvetica Neue`) in `render_config.named_font` and bind exact 6-digit `#RRGGBB` hex tokens per semantic role—Nano Banana 3 directly honors named fonts and hex swatches.
- **Layer-Ready Separation**: Prefer crisp closed contours, clean background washes, and zero blurred gray shadows so both `SVG_LAYERING` and 4-layer RGBA decomposition separate cards, connectors, and text cleanly.
