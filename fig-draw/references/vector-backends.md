# Deterministic Vector Backends (HTML/SVG & Typst)

Use a deterministic vector backend only when the user requests or authorizes it—typically for equation-dense frameworks, exact orthogonal tensor topologies (`classic-technical`), structured tables, or measured plots where raster image models struggle with exact typography and wiring.

## Shared FigureSpec@1 Contract

Switching to a vector backend replaces only the **rendering step**; scientific grounding, style selection, `FigureSpec@1` validation, and `RenderAudit@2` still apply in full:

1. Compile and validate `FigureSpec@1` first (`validate_figure_spec.py --render-ready`).
2. Keep `style_profile`, `semantic_color_roles`, `visible_text`, and `topology` as the single source of truth.
3. Export a high-DPI PNG (or PDF + PNG preview) to `FigureSpec.output_path`, run `init_render_audit.py --clean-metadata`, inspect the rendered output visually, and validate `RenderAudit@2`.

## Option A: HTML/CSS + Inline SVG (Headless Browser Export)

Best for `pastel-airy-ui` or `classic-technical` diagrams needing crisp cards, CSS grid/flexbox alignment, orthogonal `<svg>` Bezier/polyline connectors with `<marker>` arrowheads, and exact webfont/CJK/KaTeX math rendering.

- Size the root container to the target pixel canvas (e.g. `1920x1080` for `16:9`, `1600x1200` for `4:3`) with `overflow: hidden` and solid background matching `FigureSpec`.
- Compute SVG connector endpoints from actual card bounding boxes (`getBoundingClientRect()`) in a tiny inline `<script>` so arrows attach cleanly to box edges without crossing text.
- Render to PNG/PDF via local Playwright/Chromium (`--screenshot` / `page.pdf()`) when available, keeping the `.html` source beside the deliverable.

## Option B: Typst + CeTZ / Fletcher

Best for publication PDF figures with heavy LaTeX-grade mathematics, multi-line tensor notation, and crisp vector export (`typst compile --format svg|pdf|png`).

- Map `semantic_color_roles` directly to Typst `#let` color tokens.
- Use native Typst math (`$F_theta$`, `$x_(t+1)$`)—unlike raster prompt prose, Typst compiles math typesetting deterministically.
- Export both `.pdf` (for LaTeX `\includegraphics`) and `.png` (for `RenderAudit@2` visual inspection).

## Option C: Nano Banana 3 Native Layered SVG (`task="svg_layering"`)

When running against `gemini-nano-banana-3` (`google-genai >= 3.8.0`, `api_version="v1beta"`), set `render_config.task = "svg_layering"` and an `.svg` `output_path` (`scripts/nano_banana.py compile <spec.json> --mode svg_layering`).

- Best for graphic/editorial/technical architectures (`pastel-airy-ui`, `classic-technical`, `illustrated-modular`) where separate `<g>` layers and live `<text>` nodes are desired directly from the model.
- Always sanitize, align `<text>` against `FigureSpec.visible_text`, and optionally bridge to multi-layer `.pptx` via `fig-pptx/scripts/nb3_layers.py ingest-svg`.
