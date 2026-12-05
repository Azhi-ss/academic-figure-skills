# Academic Palettes — Single Source of Truth

12 classic presets, four pastel-airy schemes, and paired illustrated semantic-zone tokens (I1). Load this file for hex values or style routing; do not keep private copies.

## Decision order

1. explicit user colors, style, print and accessibility requirements
2. supplied reference-image grammar (highest-priority inferred source: extract composition, panel surfaces, outline strength, shadow, typography, icon style, nesting, density, arrow grammar, paired fill/outline colors; copy no labels, brand assets or method content)
3. hard production constraints (grayscale output, text contrast)
4. figure semantics and zone relationships
5. an existing paper-wide color system or explicit submission rule
6. conservative default

`module_count` is a density clue only; it never triggers monochrome. Venue or domain ("Nature", "CVPR", "biology", "robotics") is not a color instruction; use it only when it supplies a concrete constraint (official grayscale rule, paper-wide system, required plot palette, accessibility, reference figure).

| Missing evidence | Default |
|---|---|
| no reference or cue, classic technical figure | **Okabe-Ito** |
| explicit airy UI / token figure | **P2 Cool Research** |
| narrative framework, agent or scientific workflow | **I1 Illustrated Zones** |
| accessibility unspecified | colorblind-aware dual encoding + validated text contrast |

Always state the branch (`user`, `reference`, `scene`, `default`) and offer one alternate.

## Style profiles first

Palette values need a surface and line treatment, so select a profile before assigning tokens.

| Signals | Profile | Visual grammar |
|---|---|---|
| technical stack, compact network, classic vector, strict print | **`classic-technical`** | restrained geometry, fine borders, white or near-white modules, compact sans labels |
| airy, token flow, interface-like, soft cards | **`pastel-airy-ui`** | white cards, subtle border/shadow, floating pills and tokens, generous whitespace |
| hand-drawn academic infographic, modular narrative, agent/scientific workflow, tinted zones | **`illustrated-modular`** | asymmetric regions, soft semantic-zone fills, deep navy-indigo (`#1E2B58`) or dark same-hue outlines, ≥60% open borderless visual vignettes, zero blurred shadows (optional 2–3px zero-blur solid `#1E2B58` offset shadow strictly on deterministic gate/store white subcards), upright modern rounded sans-serif with 3-tier weight hierarchy |
| supplied reference fits no preset | **`reference-led`** | observed grammar overrides defaults; never assume an illustrated surface |

Do not force a reference into a binary classic/pastel label; a figure may combine a flat canvas, tinted modular zones and editorial illustration. State the observed properties so the combination is intentional.

### Pastel airy UI schemes

Body text stays neutral `#24323D`; the accents below are heading colors on white (re-validate before putting small text on a tinted token).

| Scheme | Scene | Soft fills | Heading accents on white |
|---|---|---|---|
| **P1 Warm ML** | playful, teaching, human-centered | `#FFD0D0` `#BBDEFB` `#FFF3C4` `#E1BEE7` `#C8E6C9` | `#A93636` `#146C61` `#6A5ACD` `#2F7430` |
| **P2 Cool Research** | calm token-centric research | `#B3E5FC` `#C5CAE9` `#CFD8DC` `#B2DFDB` `#D1C4E9` | `#1565C0` `#3949AB` `#006F65` |
| **P3 Earthy Warm** | natural or embodied direction | `#FFE0B2` `#D7CCC8` `#C8E6C9` `#E0E0E0` `#EFEBE9` | `#6D4C41` `#827717` `#2E7D32` |
| **P4 Airy Agentic BO** | surrogate backend, agent decision, charcoal eval anchor | `#FAE8DC` (Peach) `#DBE7FB` (Periwinkle) `#4B5563` (Slate) `#E9E9EC` (Gray) | `#1E293B` `#0F172A` `#FFFFFF` `#334155` |

With a reference present, derive its token pairs instead of snapping to the nearest scheme.

## I1 Illustrated Zones — paired semantic tokens

Each token is a coordinated surface system; `title_text` meets normal-text contrast on its fill (primary headings/ink may unify on deep navy-indigo `#1E2B58`, with secondary captions in muted slate-indigo `#3B4A78` or `#24323D`).

| Token | `soft_fill` | `dark_outline` | `title_text` | `icon_accent` |
|---|---|---|---|---|
| **I1 Blue** | `#EDF4FB` | `#194166` | `#163E64` | `#2E6B9E` |
| **I1 Green** | `#F3FBF0` | `#3B7D23` | `#2F681D` | `#4E8D36` |
| **I1 Peach** | `#FBE3D6` | `#A94417` | `#9E3F13` | `#C65A22` |
| **I1 Purple** | `#F5ECF5` | `#77206E` | `#65185E` | `#8B3B83` |
| **I1 Cyan** | `#DBF3FE` | `#236E96` | `#195876` | `#2F81A8` |
| **I1 Gold** | `#FBF1D1` | `#856B1B` | `#66500F` | `#9B7B1C` |
| **I1 Coral** | `#FDE8E5` | `#B83A2F` | `#8F2A24` | `#C94D42` |

Material: pure white outer canvas; 1.5–2px zone outlines; 8–16px corner radius scaled to output; **zero blurred gray drop shadows**; ≥60% open borderless vignettes directly on zone washes, with crisp white one-level subcards (optional 2–3px zero-blur solid `#1E2B58` offset shadow) reserved strictly for deterministic gates, commitment contracts, and external stores; unified deep navy-indigo `#1E2B58` executed arrows, `#7E57C2` purple dashed advisory/audit arrows, and `#2E7D5B` emerald green cross-round state/memory update arrows (harmonious 3-zone editorial triad validated on `arXiv:2610.17832`: sky `#E3F2FD` / cream-apricot `#FFF4E0` / sage `#E8F5E9`).

## Semantic color binding

Bind tokens to the roles present in the current paper and keep the binding across its figures. Defaults (customizable); repeated roles reuse a token, and adjacent unrelated zones also differ by label, geometry or line style.

| Domain | Role → token (visual metaphor) |
|---|---|
| Multi-stage pipeline | Input/raw data/context → Green · Representation/encoders → Blue · Core mechanism/transformation → Peach (hero zone) · Optimization/supervision/loss → Purple · Output/evaluation → Gold |
| Neural architecture | Tokens/embeddings → Green (token pill, feature map) · Backbone → Blue (stacked orthogonal blocks) · Fusion/attention core → Peach (heatmap matrix) · Loss/objective → Purple (constraint box, curve) · Prediction head/task → Gold (terminal pill) |
| Agentic/scientific loop | Reasoning/policy/planner → Blue · Evidence/context/observation → Green · Deterministic harness/tool execution → Peach · Advisory/feedback/uncertainty → Purple (dashed arrow) · Memory/provenance → Cyan (database/checkpoint) · Final output/report → Gold · Exception/guardrail/stop → Coral (STOP boundary) |
| Dual-fidelity / BO loop | High-fidelity real experiment/discrepancy → Coral · Low-fidelity LLM prior/surrogate → Blue · Candidate selection/acquisition → Peach · Gating criterion → neutral decision diamond with green/red status badges · Prior knowledge/constraints → Green or Slate |

## Scene → palette decision

After user and reference requirements, apply hard constraints, then figure semantics.

| Constraint | Choose | Alternate |
|---|---|---|
| strict B&W / grayscale print | **Print-Safe Gray** | Grayscale |
| theory paper, no color budget | **Grayscale** | Print-Safe Gray |
| accessibility required | start from Okabe-Ito / ML TopConf Colorblind / a verified monochrome ramp, then dual-encode and test (a palette name proves nothing) | — |
| match existing Matplotlib Tab10 plots | **ML TopConf Tab10** | ML TopConf Colorblind if a11y matters more |
| reference has tinted zones and strong outlines | **Illustrated modular + derived pairs** | I1 |

| Figure type | Prefer | Alternate |
|---|---|---|
| Overall framework, technical pipeline | Okabe-Ito | ML TopConf Colorblind |
| Overall framework, modular narrative | **Illustrated modular + I1** | reference-derived pairs |
| Network architecture | Okabe-Ito or Blue Monochrome | Nature Blue |
| Module detail | **Blue Monochrome** | Okabe-Ito |
| Comparison / ablation (few panels) | Purple-Green | Okabe-Ito |
| Dense multi-panel ablation | **ML TopConf Deep** | Purple-Green |
| Data behavior (curves, heatmaps, t-SNE) | ML TopConf Colorblind | Okabe-Ito |
| Qualitative image grids | Okabe-Ito accents only | Grayscale frames |

| User says | Family → palette |
|---|---|
| 高级 / 克制 / 顶刊 | ask for observable traits or use a reference; no venue-name default |
| 科技感 / 工程感 / 干净 | `classic-technical` → Blue Monochrome or Okabe-Ito |
| 柔和 / 空气感 / token 卡片 | `pastel-airy-ui` → P2 |
| 手绘 / 叙事 / 模块拼图 / agent 框架 | `illustrated-modular` → I1 or reference-derived pairs |
| 活泼 / 教学感 | `pastel-airy-ui` or `illustrated-modular` → P1 or derived pairs |
| 自然 / 生物感 | Warm Earth, P3 or illustrated zones; state the accessibility tradeoff |
| 不要花 | any coherent profile; fewer active zones; monochrome only if hierarchy stays clear |
| 和实验曲线一个色 | `classic-technical` → ML TopConf Tab10 / Colorblind |
| 黑白印刷 | `classic-technical` → Print-Safe Gray / Grayscale |
| 配色随便 | profile from content → Okabe-Ito / P2 / I1 |

## Classic presets

Every preset has `fill #FFFFFF`. Dual-encode categories and test the rendered figure; never infer a preset from venue or domain alone.

| # | Preset | primary | secondary | tertiary | text | section_bg | border | arrow | Use |
|---|---|---|---|---|---|---|---|---|---|
| 1 | **Okabe-Ito** | `#0072B2` | `#E69F00` | `#009E73` | `#333333` | `#F7F7F7` | `#767676` | `#4D4D4D` | default polychrome categorical start |
| 2 | **Blue Monochrome** | `#1565C0` | `#42A5F5` | `#90CAF9` | `#212121` | `#F5F8FC` | `#607D8B` | `#37474F` | module detail; grayscale-friendly |
| 3 | **Warm Earth** | `#C0392B` | `#E67E22` | `#F39C12` | `#2C2C2C` | `#FDF6EC` | `#8D6E63` | `#5D4037` | explicit earth-toned direction |
| 4 | **Purple-Green** | `#6A1B9A` | `#2E7D32` | `#AB47BC` | `#1A1A1A` | `#F8F5FC` | `#7B1FA2` | `#4A148C` | two-category comparison/ablation; never bind a hue to "ours" without the spec |
| 5 | **Grayscale** | `#212121` | `#616161` | `#9E9E9E` | `#111111` | `#F5F5F5` | `#757575` | `#424242` | grayscale/print-only; separate categories by shape and line weight |
| 6 | **Teal-Coral** | `#00695C` | `#E64A19` | `#26A69A` | `#212121` | `#F0F9F8` | `#00796B` | `#004D40` | explicit teal/coral contrast |
| 7 | **ML TopConf Tab10** | `#1F77B4` | `#FF7F0E` | `#2CA02C` | `#1F2937` | `#F8FAFC` | `#64748B` | `#334155` | match existing Tab10 plots |
| 8 | **ML TopConf Colorblind** | `#0173B2` | `#DE8F05` | `#029E73` | `#1F2937` | `#F8FAFC` | `#64748B` | `#334155` | muted colorblind-aware start |
| 9 | **ML TopConf Deep** | `#4C72B0` | `#DD8452` | `#55A868` | `#1F2937` | `#F8FAFC` | `#64748B` | `#334155` | multi-panel ablation, dense grids |
| 10 | **Print-Safe Gray** | `#000000` | `#333333` | `#666666` | `#333333` | `#F7F7F7` | `#666666` | `#4D4D4D` | strict black-and-white print |
| 11 | **Journal Standard** | `#1F77B4` | `#FF7F0E` | `#2CA02C` | `#1F2937` | `#F8FAFC` | `#64748B` | `#334155` | several verified categories; extra accents `#D62728` `#9467BD` `#8C564B`, activated only when needed |
| 12 | **Nature Blue** | `#1B3A5C` | `#2E6B9E` | `#5BA0D0` | `#333333` | `#F7F7F7` | `#5B7890` | `#4D4D4D` | continuous single-family hierarchy or explicit restrained-blue direction; extra gray `#8EAEC4` |

Monochrome (Blue Monochrome, Nature Blue) gives one hue family separated by lightness, border and label, which suits hierarchy inside one conceptual family. Semantic-zone color (Okabe-Ito, I1, custom pairs) gives role-based fill/outline pairs plus shape, which suits readers scanning distinct subsystems.

## Production checks

- Preserve explicit user constraints and reference grammar unless accessibility or print requires an explained adjustment.
- Use the fewest semantic tokens that keep roles scannable; no module-count or three-hue cutoff.
- Dual-encode important categories with label, shape, border, icon or line style.
- Normal text vs its actual background ≥ 4.5:1 (no pale accents for small text); essential outlines, arrows, markers and focus boundaries ≥ 3:1; lighter dividers are decorative only.
- Avoid unintentional gradients, glossy 3D chrome, photorealistic decoration and rainbow ordering unless a reference deliberately uses them legibly.
- Check the downscaled figure and a grayscale preview before handoff.

## Palette Decision handoff

Emit with every Palette Decision: user constraints, reference grammar (or `no reference supplied`), hard constraint fired (print / accessibility / match plots), primary + alternate, and branch (`user` / `reference` / `scene` / `default`).

```
style_profile: <classic-technical | pastel-airy-ui | illustrated-modular | reference-led>
style_preset: <named library variant | none>
reference_grammar: <summary | none>
palette_or_token_set: <name>
canvas / body_text / arrow / divider: <hex>
semantic_zone_tokens:
  <role>: {soft_fill: <hex>, dark_outline: <hex>, title_text: <hex>, icon_accent: <hex>}
reason: <one line>
accessibility: colorblind-aware-tested | needs dual encoding/testing | print-only
```

Add only the semantic zones the figure needs; validate text contrast, colorblind distinguishability and grayscale reproduction.
