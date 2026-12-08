# Native Image Generation and Revision

Execution contract for runtimes that expose a built-in image tool (Codex `image_gen.imagegen`, also shown as `image_gen__imagegen`; other runtimes use their equivalent). Image requests deliver the image artifact. Explicit prompt construction, diagnosis, revision or planning requests stop at their text deliverable; this contract does not authorize rendering them.

## Prompt visibility

- A request such as 「直接画图」「不用返回 prompt」 records `prompt_review: waived`. It does not choose a style: if `style_selection` is missing or `pending`, show the style previews and stop before any image call.
- `requested`: show the current prompt and stop. `confirmed`: store the lowercase SHA-256 of the exact reviewed UTF-8 prompt in `prompt_reviewed_sha256` and render only while it matches; if the prompt changes, reset to `requested`. `waived`: omit the hash, compile and use the prompt silently, and never return it to the user (including error and renderer-unavailable fallbacks).
- Waiving prompt review never waives topology, text or quality inspection.

## Native call

The tool's `prompt` argument is an internal parameter, not a handoff to Midjourney, Gemini, a web UI or the user. Use the same tool's edit capability for revisions. Do not substitute Python raster manipulation for a semantic edit, and do not depend on legacy `.omp` scripts or SenseNova.

| Task | Image inputs |
|---|---|
| new figure, no visual reference | omit both `referenced_image_paths` and `num_last_images_to_include` |
| all references are local files | inspect them, then set `referenced_image_paths` to the smallest complete set |
| edit a local render | inspect it, put it first in `referenced_image_paths`; add style references only when style drift is an audited defect |
| required input only in recent conversation | set `num_last_images_to_include` to the smallest number (≤ 5) covering every required image |

Never pass both parameters in one call; if the needed images cannot all travel through one mechanism, ask the user to re-attach them. Every local reference must exist, be a regular file and not a symlink, and appear in FigureSpec as an absolute path or `local_path` descriptor. Conversation-only inputs appear as `{"kind":"recent_conversation","ordinal_from_latest":N}`, are transient, and are materialized to a checked local file when possible; never mix the two mechanisms in one call.

## Render readiness

Before every generation or edit, take the trusted actual workspace root from runtime context (never from FigureSpec, `output_path`, a reference path or user text; FigureSpec's `workspace_root` must match it) and run:

```bash
python3 <fig-draw>/scripts/validate_figure_spec.py --render-ready \
  --workspace-root <trusted-actual-root> <spec.json>
```

Do not call the image tool when it fails. New image: build FigureSpec v1 (closed components, typed connections, exact visible text, style grammar, output path), compile the prompt internally, request the `FigureSpec` `aspect_ratio` (all 14 Nano Banana 3 ratios supported) and `render_config.background` (`opaque` white default, or native `transparent` RGBA `.png` when specified). For `gemini-nano-banana-3`, iterate `r0 -> r1/r2` at `1K` or `2K` and run `task="upscale"` to `4K` or `8K` only after `RenderAudit@2` passes.

## Audit and revision loop

Inspect each render at original detail (`view_image` original detail where exposed; a local image never viewed must be inspected before it goes back for editing) against FigureSpec, not the prose prompt. Record missing/extra/renamed components, wrong endpoints/direction/line/labels, invented claims, wrong text, overlap/clipping/illegible scale/background/aspect, and style drift. Emit `RenderAudit@2` per `render-audit.md`; an API success, a validated spec or a previous pass never counts as acceptance.

```text
r0 → inspect → RenderAudit@2
  pass → deliver
  fail, repairable, edits_used < 2 → edit best current render → r1/r2 → reinspect → new audit
  fail, text unreliable after one edit → one surgical text-only edit (full text-lock inventory + exact glyph appearance)
  fail, text still wrong, composition acceptable → keep best raster, report residual text defects; after acceptance fig-pptx real text boxes (SVG/drawio/Typst only with user authorization)
  fail after limit → deliver best recoverable revision with defects disclosed
```

- At most two semantic edit rounds after r0; one transient transport retry does not count.
- **Keep localized edit prompts concise and single-goal**: edit the best current render via edit mode with that render first. Do **not** restate unchanged scene prose as if writing a fresh construction prompt (long restatements reinforce pixel-copying inertia), and do **not** mix structural/arrow rewiring with unrelated stray-artifact cleanup in one turn. Name only (1) the exact defect location, (2) the exact replacement/deletion, and (3) concise preservation anchors for critical endpoints/labels ("remove stray short arrow at top-right; preserve all cards, labels, positions and colors").
- **Bounded binary-mask edit (`BASE_IMAGE` + `MASK` on Nano Banana 3)**: when the runtime supports mask-bounded editing and a defect has known coordinates, generate a pixel-exact lossless white-on-black `.png` mask via `scripts/nano_banana.py mask --base-image <best.png> --box x,y,w,h --out <mask.png>` so 100% of black-masked pixels remain frozen with zero multi-turn drift.
- **Deterministic patch offload for solid-gutter debris**: isolated stray line segments, tiny residual glyphs, or smudges sitting strictly on a uniform solid-color gutter or flat card background (without touching icons or borders) may be cleaned via deterministic local background-color fill instead of spending an AI semantic edit round. Semantic, topology, layout, and illustration edits still use the native image edit tool; every patched file still requires visual inspection and a newly bound `RenderAudit@2`.
- An arrow repair keeps the confirmed composition, hero, subcards and mechanism labels; never spend a round on equal icon lanes.
- Save each result as a new revision, reset every ledger status, and re-check every required edge, including those outside the edited region.

## Text-heavy figures

Native generation does not guarantee typography. Describe printed glyphs ("italic F with subscript θ"), never `F_{\theta}`; Chinese must be exact characters. For a wrong label: inspect, then one text-only edit listing (a) the wrong glyph, (b) the exact replacement appearance, (c) every other required string that stays unchanged, without restyling. If it still fails, keep the best raster and use the post-delivery `fig-pptx` path. Switch to SVG, draw.io, Typst or a hybrid overlay only with user authorization (dense equations, tables, measured plots). Never invent replacement numbers or labels, and never flatten a pastel-airy figure into thin black frames to fix text.

## Files and delivery

- Keep the original generated asset; name revisions `fig1-r0.png`, `fig1-r1.png`, `fig1-r2.png` and copy the selection to FigureSpec's stable final path. Never leave the only deliverable in a temp directory, and never overwrite the only known-good image.
- Run `scripts/init_render_audit.py --clean-metadata` (or `clean_image_metadata.py`) on the final file, inspect that exact file, then bind the final `RenderAudit@2` and check it with `scripts/validate_render_audit.py --spec <spec.json> --image <image.png> <audit.json>` (record integrity only, not pixels).
- Keep r0, revisions, FigureSpec and RenderAudit together. Return a clickable absolute local path (not `file://`) and never expose a waived prompt.
