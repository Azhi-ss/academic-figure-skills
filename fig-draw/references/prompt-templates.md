# Prompt Scaffolds for Academic Figures

Use these as fillable examples, not universal composition requirements. Make decisions using `prompt-design-logic.md`, then follow the single order in `json-to-prompt.md`. Remove unused clauses and all placeholders before rendering. The prose blocks are renderer input; surrounding Markdown is documentation only.

## Construct: compact scientific brief

Before filling this scaffold, settle or reuse the style grammar and let it shape composition, visual anchors and text capacity. Its later paragraph records already-made decisions; it is not a post-hoc style patch. See `prompt-design-logic.md` for reference-image and style-only revision handling.

```text
Create a [figure type] explaining [one scientific question and supported answer]. Do not imply [important forbidden claim].

The reading order is [order]. Put [main mechanism] in [position], with [supporting context] in [relative positions]. Separate [actual responsibility domains] and reserve [connector channel]. Show [required components and their declared visual anchors]; use plain labelled nodes where illustration adds no meaning.

Draw exactly these connections: [source, target, direction, semantic kind, line style, exact edge label for each edge]. Do not draw [high-risk forbidden shortcuts] or any other inter-module connection.

Visible text is limited to [exact approved inventory grouped by region]. Keep [parameters, evidence and long explanation] in the external caption, not on the canvas.

Use [observable marks, fills, stroke, typography and illustration grammar]. Map [actual semantic role] to [soft fill, dark outline/title, accent]; distinguish [critical classes] with [line/shape/label cue] as well as color. [Applicable exclusions and legibility constraints]. Aspect ratio [ratio].
```

A prompt-only request ends with this brief and known uncertainties; it does not require a renderer call or an invented filesystem output path.

## Choose a composition that answers the question

| Scientific story | Candidate composition |
|---|---|
| Repeated optimization or research cycle | hero loop or storyboard |
| Separate responsibility/authority domains | asymmetric modules or layered boundary |
| Truly sequential execution | pipeline |
| Central operation with supporting context | central mechanism with satellites |
| Alternatives or interventions | balanced comparison grid |
| Quantitative behavior | deterministic plots from underlying data |

Approximate area allocation can help a crowded design, but no layout, panel ratio or icon count is mandatory.

## Illustrated agent / multi-agent region

Use only when roles and their interactions are supported. Replace the relevant component clause in the construct brief:

```text
Represent [actual proposing role] as a small hand-drawn robot beside [its decision output], with the short illustrative question [approved text]. Show [supported reviewer roles] producing [bounded assessments]. Use [independent advisory arrows, or evidenced message-exchange edges] into [declared consumer]. Keep [actual executor] visually separate. These illustrative speech bubbles are explanatory, not a transcript. Do not imply that reviewers execute experiments or manufacture observations.
```

A request for more agents is not evidence of debate, voting or consensus. A subgraph shows interactions only when those interactions exist; otherwise draw distinct evaluators and their actual outputs.

## Mechanism detail

Use this purpose/composition clause when a system overview already exists:

```text
Explain where [specific contribution] operates: [its input/state], [operation or eligibility condition], and [result consumed downstream]. Arrange these as [evidence-supported layout], keeping the operation dominant. Include a context inset only if needed to locate the mechanism within the full system. Do not repeat the entire overview or add unsourced performance claims.
```

Follow with the same full edge inventory, visible text and visual grammar. There is no fixed Fig2 panel count.

## Diagnose: user-facing response shape

This is analysis, not a renderer prompt:

- Problem: the exact conflicting or missing clause.
- Consequence: a risk inferred from prompt text, or a defect observed in a specified image.
- Minimal correction: the smallest design/wording/backend adjustment.
- Preserved meaning: nodes, edges, labels or authority that must not change.

No image means no claim of observed pixel defects. Do not alter files or generate a replacement merely because diagnosis is complete.

## Revise prompt: full replacement

First state “Changed: [allowed deltas]. Preserved: [critical nodes, edges, text and boundaries]. Unverified: [remaining evidence gaps].” Then provide a complete updated construct brief, not just appended instructions. For color-only changes, compare component/connection/label inventories against the baseline and leave them identical.

## Edit image: local repair with global preservation

```text
Edit the supplied baseline image [revision]. The observed defect is [specific visible defect]. Remove [incorrect item] and replace it with [exact corrected item and route]. If the defect is typography, describe the printed glyph (for example: italic F with subscript θ below the baseline; never a visible underscore or the source spelling F_{\theta}) and list every other required string that must stay unchanged, including exact Chinese characters. Preserve these critical connections: [full endpoint, kind, direction and line list], these labels [full visible-text inventory], and these authority boundaries [list]. Keep [unaffected composition and style]. Do not restyle the figure, and do not introduce [forbidden relation]. Save a new revision; do not recreate unrelated regions.
```

Version naming and saving are execution instructions, not canvas text. Reinspect all required edges in the new image; successful repair of the target alone is not a passing audit.

## Data figures and precise text

For measured curves, heatmaps, tables or mathematical plots, use actual data and a deterministic renderer. Image generation may supply a conceptual illustration, but must not invent numerical results. For a few unstable labels on an otherwise accepted schematic, prefer the existing `fig-pptx` text-box path after delivery. Request an alternate text/vector backend only within user authorization and active tool policy.
