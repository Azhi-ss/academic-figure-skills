# FigureSpec to Image Prompt Compilation

Compile settled design decisions into rendering instructions without changing scientific content. This is the single compiler. Use `prompt-design-logic.md` first for construction, diagnosis, or revision; do not infer new science during compilation.

## Invariants

1. Preserve every declared component and every edge's endpoints, direction, kind, line semantics and label.
2. Add no unsourced dimensions, formulas, claims, legends, icons or capabilities. A reference supplies style, not evidence for the target method. Omit generic engineering boilerplate (such as `DataLoader`, `Trainer`, `Logger`, `ConfigParser`, `Checkpoint`) completely from components, `visible_text`, `caption_notes`, and `prompt` prose unless systems infrastructure is the paper's contribution.
3. Only approved `visible_text` and explicitly reconciled component/edge labels are visible. If local label fields and the global inventory disagree, repair the design before compiling.
4. Evidence pointers, caption notes, JSON keys and production metadata are not visible. Hex colors are style instructions, not labels.
5. Reference images remain structured image inputs when supported; prose does not replace reference conditioning.
6. Use compact natural-language paragraphs, without Markdown headings, emphasis, bullet markers or tables around instructions. Do not remove approved scientific symbols merely because they resemble markup.
7. Prompt-only output does not claim rendering or visual validation occurred. A draft brief may precede render-ready FigureSpec; never fabricate output paths to satisfy a prompt-writing request.

## One compilation order

This is the prose order, not the design-decision order. Settle the style grammar before finalizing layout; composition and component descriptions must already embody it even though detailed style tokens appear in section 5. If only a content brief exists, return to design before compiling, rather than appending a style slogan to an otherwise frozen prompt.

### 1. Purpose

Name the figure type and one communication goal. State the dominant scientific mechanism and any high-risk meaning to avoid. Default to no overall canvas title; when requested, lock exactly one short non-banner title.

### 2. Composition and components

Describe the reading order, dominant region, supporting groups and connector channels. Use approximate proportions only when they help, not for every container. Nest cards only when they express real hierarchy; a comparison grid need not have a hero region.

For illustrated-modular, state the unequal region proportions, keep at least 60% of stages as open borderless visual vignettes floating directly on their soft zone washes (such as task inputs, utility curves, score heatmaps, and memory networks), and reserve crisp white one-level subcards (≤40%, with optional 2–3px zero-blur solid navy-indigo `#1E2B58` offset shadow) strictly for deterministic gates, commitment contracts, and external lookup stores. Put each concise middle-dot noun caption in its cluster's prose, keeping overview schematics free of dense formula subscript soup unless explicitly required. Do not compile one framed card or generic office icon per component.

Describe optional visual anchors already selected in the spec. A label-only node is valid. A useful hero schematic may replace several repetitive icons. No mandatory icon + mini-plot + math-card bundle.

Select visuals by the role they explain, not by the field's stereotypes:

| Meaning to communicate | Possible visual, if declared |
|---|---|
| Propose or reason about an action | small line-art agent with one short decision question |
| Independent assessment | reviewer role and bounded advisory output; no invented consensus |
| Uncertainty or acquisition | sourced schematic curve or actual deterministic plot |
| Representation or transformation | token stream, tensor slices or connection matrix |
| Experiment or observation | actual supported apparatus or measured-data symbol |
| Memory and provenance | record stack or event graph, distinct from validation |

Do not insert a GP surface, threshold test, coupling formula or wet-lab robot merely because the paper concerns optimization. Any illustrative curve without measured data must be identified as schematic in approved labels or caption notes. Quantitative plots use actual data and deterministic plotting.

### 3. Closed topology

Translate each declared edge exactly once, identifying source and target by visible label and region when necessary. Include direction, semantic kind, line style and exact label when present. Internal IDs identify checks and are not visible labels unless separately approved.

For example: “Draw a solid forward executed arrow from Selection to Experiment, labelled Submit. Draw a dashed advisory arrow from Review to Fusion.” Use this only when those nodes and edges are actually declared.

State prohibited shortcuts explicitly where they would change meaning, then “Draw no other inter-module connections.” Spatial proximity never implies an edge. Preserve distinct bidirectional or backward edges without silently converting them to a forward pipeline.

### 4. Visible text

Provide a closed list of exact visible strings, grouped by region, written as they must **appear** on the canvas. For math, describe the printed glyph (italic *F* with subscript θ; *x* with subscript *t*+1) instead of pasting `F_{\theta}`, `x_{t+1}`, or other source spellings that the model may draw as a visible underscore, backslash, or braces. For Chinese, list the exact characters; do not paraphrase or switch to pinyin. Distinguish plot labels and necessary legends from caption-only parameters, evidence and caveats. Never ask for rendered placeholder text or production instructions, and never invent a label to fill a gap. A closed inventory is an intent constraint, not an OCR guarantee.

### 5. Visual grammar and semantic color

Describe marks, stroke character, fills, typography, spacing, illustration level and shadow policy, then map actual roles to paired soft fill / dark outline-title / optional accent tokens. Add non-color encodings for scientifically important distinctions.

Representative profile patterns:

- `pastel-airy-ui`: white canvas, floating pastel/white cards with faint neutral borders or subtle elevation, dashed scope boundaries, color carried by pills/tokens/curves.
- `classic-technical`: restrained strokes (`1.5px`-equivalent), mostly white modules with subtle group tints, neutral sans-serif labels, exact orthogonal wiring.
- `illustrated-modular`: low-saturation pastel regions, thin harmonious borders with deep navy-indigo (`#1E2B58`) structural ink, ≥60% open borderless visual vignettes paired with crisp white deterministic gate/store cards (optional `2–3px` zero-blur solid `#1E2B58` offset shadow, zero blurred gray drop shadows), upright modern geometric-rounded sans-serif with 3-tier weight contrast (ExtraBold zone headers, SemiBold stage titles, Regular `#3B4A78` captions; never unrequested Comic Sans/chalkboard handwriting), and graphic arrow-swatch legends rather than literal prose (`Solid arrow = ...`).

Style exclusions must agree with the selected grammar. A declared scientific 3D surface is not “3D chrome”; do not request it and simultaneously forbid all 3D. White is the common default when `render_config.background` is `opaque` (or unset), not an override of a user-approved background. When `render_config.background` is `transparent` (Nano Banana 3 native RGBA PNG), omit `opaque white canvas` and request crisp anti-aliased RGBA silhouettes on a clean transparent background with no backdrop plate. When targeting Nano Banana 3 (`gemini-nano-banana-3`), explicitly name the target font family (`render_config.named_font`, e.g., `Plus Jakarta Sans`, `Nunito`, or `Inter`) and bind exact 6-digit `#RRGGBB` tokens per semantic role; when `render_config.task` is `svg_layering`, specify clean separate vector groups for background zones, module cards, directional connectors, and live editable text.

### 6. Defect constraints and geometry

End with specific failure prevention: no extra edges, role confusion, duplicate labels, unreadable text, overlap or clipping; add only applicable style exclusions. State aspect ratio and final-scale legibility intent. Physical width and exact point sizes are export/audit metadata, not a guarantee from a raster model. Keep unwanted style or domain nouns (such as `cartoon`, `comic`, `hand-drawn`, or `robot` on technical or non-AI figures, plus omitted boilerplate class names) in structured `negative_constraints` / `must_not_claim` rather than naming them inside `prompt` prose—image text encoders attend to named nouns even when negated; state the desired visual geometry positively in `prompt`.

## Fillable compact-prose scaffolds

Use these as fillable patterns after finishing `prompt-design-logic.md`, removing unused clauses and placeholders before rendering.

### Construct brief

```text
Create a [figure type] explaining [one scientific question and supported answer]. Avoid implying [important forbidden claim].

The reading order is [order]. Put [main mechanism] in [position], with [supporting context] in [relative positions]. Separate [actual responsibility domains] and reserve [connector channel]. Show [required components and their declared visual anchors]; use plain labelled nodes where illustration adds no meaning.

Draw exactly these connections: [source, target, direction, semantic kind, line style, exact edge label for each edge]. Omit [high-risk forbidden shortcuts] and any other inter-module connection.

Visible text is limited to [exact approved inventory grouped by region, written by printed glyph appearance]. Keep [parameters, evidence and long explanation] in the external caption, not on the canvas.

Use [observable marks, fills, stroke, typography and illustration grammar]. Map [actual semantic role] to [soft fill, dark outline/title, accent]; distinguish [critical classes] with [line/shape/label cue] as well as color. [Applicable exclusions and legibility constraints]. Aspect ratio [ratio].
```

### Illustrated agent / multi-agent clause

Use only when agent roles and real interactions are evidenced:

```text
Represent [actual proposing role] as a small hand-drawn character beside [its decision output], with the short illustrative question [approved text]. Show [supported reviewer roles] producing [bounded assessments]. Use [independent advisory arrows, or evidenced message-exchange edges] into [declared consumer]. Keep [actual executor] visually separate.
```

### Edit image (local repair with global preservation)

Use this scaffold only when the current render is actually available and passed as the first reference image. A spec revision without an attached render (for example a corrected `FigureSpec` written before any image exists) gets a complete standalone construct brief: describe the whole corrected figure, then state the correction and the full preserved inventory inside it, so any renderer can draw it from text alone.

```text
Edit the supplied baseline image [revision]. The observed defect is [specific visible defect]. Remove [incorrect item] and replace it with [exact corrected item and route]. If repairing text, state the printed glyph appearance (for example: italic F with subscript θ below the baseline) and keep every other required string unchanged. Preserve these critical connections: [full endpoint, kind, direction and line list], these labels [full visible-text inventory], and these authority boundaries [list]. Keep [unaffected composition and style] unchanged. Save a new revision.
```

## Revisions

Update the design first. For prompt revision, state `Changed: [allowed deltas]. Preserved: [critical nodes, edges, text and boundaries]. Unverified: [remaining evidence gaps].`, then output a coherent complete new prompt; do not accumulate contradictory append-only patches. For color-only edits, keep component, connection, and label inventories identical to the baseline.

For an actual image edit, use the bounded edit scaffold above with the inspected baseline image. “Everything else unchanged” may supplement, but cannot replace, the explicit preserved-edge list. After editing, audit the entire required graph, including edges outside the edited region.

## Length and backend suitability

Use the shortest lossless brief. About 180–450 English words often works, while preserving hero proportion, nesting, mark language, and sourced mechanism lines for the selected profile. An arrow repair copies that composition unchanged. A few unstable labels stay on the raster until the figure is accepted, then use `fig-pptx` text boxes on one complete frame. Dense equations, tables, or measured plots may use HTML/SVG or Typst (`references/vector-backends.md`) when the user authorizes that backend. Preserve the user's chosen backend and current tool policies; if a switch changes the requested deliverable materially, explain and obtain direction. Never claim that prose guarantees exact geometry or typography.

## Preflight

Check before emitting or rendering:
1. Every component, connection, and label is grounded in evidence (no decorative formulas, icons, or copied reference topology).
2. `visible_text` and `prompt` contain printed glyph forms only (no `F_{\theta}`, no visible underscores, no Markdown syntax, exact CJK strings).
3. Style constraints agree with one another and with any attached reference image input.
4. No equal-card flattening (a hero or asymmetric composition stays asymmetric) and no unintended full-width top title banner.
5. `validate_figure_spec.py --render-ready` passes against the trusted workspace root before rendering.
