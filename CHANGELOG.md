# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [4.8.0] - 2026-12-09

### Added
- `fig-draw/scripts/nano_banana.py` 与 `fig-draw/references/nano-banana-3.md`：原生适配 **Nano Banana 3 (`gemini-nano-banana-3`, `google-genai >= 3.8.0`, `v1beta`)** 全套生产能力——支持透明背景 PNG（`background: transparent`）、提示词驱动的 3–6 层全画布 RGBA 拆图层（`decompose_layers`）、原生分层可编辑矢量导出（`task: svg_layering`）、零依赖纯标准库无损 PNG 二值编辑掩码生成（`nano_banana.py mask`，像素级对齐 `BASE_IMAGE + MASK` 零漂移局部返修）以及两阶段 `1K/2K` 审图草稿 → `4K/8K` 印刷超分（`plan-dpi` / `task: upscale`）请求编译与直连执行。
- `fig-pptx/scripts/nb3_layers.py`：新增通道 N 原生分层与分层 SVG 合成流水线——`ingest-layers` 自动识别独立透明文字层并对含字前景层执行 Alpha 无损抹字，将 2–6 张 NB3 RGBA 图层合成为**背景分区/模块卡片/连线独立可拖动的多图层 `.pptx` 与语义 `<g>` `.svg`**；`ingest-svg` 解析并净化 NB3 `SVG_LAYERING` 矢量输出，结合 `FigureSpec@1` 校对 `<text>` 标签、拆分上下标 `runs`，并通过 macOS 原生 AppKit `NSImage`（跨平台兼容 `rsvg-convert`/`inkscape`/`cairosvg`）无损光栅化非文字 `<g>` 图层转出多图层可编辑 `.pptx`。
- `evals/run_nb3_eval.py`：新增 Nano Banana 3 全链路 16 题爬山评测集（覆盖 14 种宽高比与 400 陷阱拦截、四通道 RGBA 透明抹字、多图层拆解合成、`SVG_LAYERING` 校对转 PPTX、二值无损掩码与 8K 印刷超分规划，区分 `train/test` 切分并兼容 `evals/build_report.py` 离线中文 HTML 报告）。

### Changed
- `fig-draw/figure-spec.schema.json` 与 `fig-draw/scripts/validate_figure_spec.py`：`aspect_ratio` 扩展至 Nano Banana 3 全部 14 种比例及 `"custom"` 像素尺寸模式；新增结构化 `render_config` 字段与静态门禁（拦截 `transparent` + JPEG `INVALID_ARGUMENT`、`transparent` 与白底约束冲突、`svg_layering` 非 `.svg` 输出、`WxH` 自定义像素与 `aspect_ratio` 互斥、`v1` 接口 400 错误及掩码无损 PNG 尺寸失配，并对直出 `4K/8K` 初稿给出成本告警）。
- `fig-pptx/scripts/ocr_erase.py`、`layout_guard.py`、`compose_pptx.py` 与 `compose_svg.py`：`ocr_erase.py` 升级为四通道 RGBA 透明感知抹字（纯透明背景上的标签直接抹回 `(0,0,0,0)`，彻底消除白块/黑块伪影）并支持 `--emit-mask`；`layout_guard.py`、`compose_pptx.py`（含零依赖标准库 OpenXML 写出器）与 `compose_svg.py` 全面原生支持 `layers[]` 多图层 RGBA 栈。
- 版本：包 4.8.0，`fig-draw` 2.6.0，`fig-analyze` 1.1.0，`fig-pptx` 2.3.0。

## [4.7.0] - 2026-12-05

### Added

- `fig-pptx/scripts/ocr_erase.py`：默认采用本地 OCR 定位 + 确定性背景色抹字（macOS 零依赖走系统内置 Apple Vision + CoreGraphics Swift 助手，Linux/Windows 自动切换纯 CPU 轻量 `rapidocr` ONNX 或 `tesseract`），支持 `--spec` 遍历 `FigureSpec@1`（`visible_text` 与 `topology.*`）自动校对文本，并对疑似数学公式/上下标、西里尔形近字误识、括号失配与低置信度文本框自动标记 `needs_review` 与 `review_reasons`，实现 0% 非文字区像素漂移。
- `fig-pptx/scripts/compose_svg.py`：复用同一份 `layout.json` 零依赖导出内嵌无损底图加顶层矢量 `<text>/<tspan>` 的混合 `.svg`，并支持调用 `rsvg-convert`、`inkscape` 或 `cairosvg` 直出 Overleaf / LaTeX 投稿级矢量文字 `.pdf`。
- `evals/run_fig_pptx_eval.py` 与 `tests/test_ocr_erase.py`：新增覆盖 7 张真实画廊图与 8 张合成真值图的 15 用例三变体（`baseline` / `v1` / `v2`）端到端评测套件及零依赖单测。

### Changed

- `fig-pptx/scripts/compose_pptx.py`、`pick_font.py` 与 `layout_guard.py`：新增纯 Python 标准库 `zipfile` OpenXML `.pptx` 写出器（无 `python-pptx` 时自动启用），补齐竖排文本框 `rotated: true` 的 DrawingML `vert="vert270"` 支持、多行文本框单行字号折算、无 `fc-list` 时的系统字体目录直扫，以及跨平台 `uv run --with rapidocr,onnxruntime,pillow,numpy,python-pptx` 指引。
- `fig-draw/scripts/validate_figure_spec.py`、`fig-draw/references/styles/*.md`、`docs/prompts/*.spec.json`、`palettes.md`、`json-to-prompt.md`、`architecture-icons.md` 与 `render-audit.md`：在 `validate_figure_spec.py` 中新增对 `prompt` 含多行列表/标题/Markdown 标记（`prompt.markdown_or_list_structure`）、原始 LaTeX 语法（`prompt.raw_latex_syntax`）及 `visible_text` 含反斜杠/下划线/脱字符公式源码（`visible_text.raw_latex_or_script`）的自动 warning 诊断与单测；全面统一 6 套内置风格规范与 7 份画廊示例 Spec（确立 `编辑手绘模块风` ≥60% 无边框开放微场景、深靛蓝 `#1E2B58` 墨线与端正无衬线三级字重并同步升级 `agentic_matribo` 对齐 `arXiv:2610.17832`；修正 `双保真度引导闭环风` 的 `style_profile` 与下标字形；补齐 `现代柔彩空气风` 通用业务映射；将全部 7 份示例 Spec 归一化为单段正向 Compact Prose 并清零下划线公式与过时软盘/齿轮图标）。
- 版本：包 4.7.0，`fig-draw` 2.5.0，`fig-analyze` 1.1.0，`fig-pptx` 2.2.0。

## [4.6.0] - 2026-12-03

### Added

- `fig-draw/scripts/init_render_audit.py`：一键剥离图片元数据、运行 spec 校验并生成绑定精确 SHA-256 与全量节点/边账本的 `RenderAudit@2` 骨架，消除手工算哈希与重抄拓扑的仪式税及哈希失效顺序冲突。
- `fig-draw/references/vector-backends.md`：为公式密集或精确框线图补充确定性 HTML/CSS+SVG 与 Typst 矢量渲染规范。
- `fig-pptx/scripts/detect_text_boxes.py`：通过原图与擦字图差分自动提取 `source_bbox`、`x/y/w/h`、`size_px` 与文字前景色。
- `evals/` 与 `.claude/hillclimb/fig-draw/`：基于 `build-eval` 规范构建 `fig-draw` 20 用例评测集、Python runner（`codex exec` + `oracle`/`null` 自检）与静态离线报告生成器。

### Changed

- 精简 `fig-draw/SKILL.md` 并统一中文行文，将重叠的 4 份提示词文档收敛为 `prompt-design-logic.md` 与 `json-to-prompt.md`（删除冗余 `image-prompt-guide.md` 与 `prompt-templates.md`），并同步修复 `docs/prompts/*.spec.json` 与样式文档中的 LaTeX 源码残留和缺失 `style_selection` 问题。
- `fig-draw/scripts/validate_figure_spec.py`：修复 macOS 系统软链（`/var`、`/tmp`、`/etc`）及可信工作区祖先路径的符号链接误报。
- `fig-pptx/scripts/pick_font.py`：修复扩展 CJK Unicode 范围笔误（`\U00020000`），补齐 macOS/Windows 常用西文与 CJK 字体，移除无条件 `sudo apt-get` 自动安装（改为 `--install-missing` 显式开启）。
- `fig-pptx/scripts/probe_palette.py` 与 `fig-pptx/references/layers.md`：新增纯色底自动探测（`solid_canvas`），白底/纯色底图支持单图擦字直出通道以保留柔彩阴影；运行目录统一迁至用户工作区 `.fig-pptx/<run-id>/`。
- 版本：包 4.6.0，`fig-draw` 2.5.0，`fig-analyze` 1.1.0，`fig-pptx` 2.1.0。

## [4.5.0] - 2026-12-03

### Changed

- 六个风格目录保留。用户说「代选 / 用默认」时：业务方案机制图用现代柔彩空气风（`pastel-airy-ui`）；只有内容明显是精确张量或网络拓扑顶会图时，才用现代前沿技术框线风。编辑手绘模块风不再写成通用推荐。
- 现代柔彩空气风的说明改为：白底、柔彩、卡片层次清楚（轻阴影或浅分层），按机制来画，不为好看堆装饰。允许为真实信息分组做浅叠卡；禁止把该风格收成细黑线框，或去掉软阴影和柔彩。
- 可见文字改为按画面字形约定来写和审计（下标写成印刷体，而不是 `F_{\theta}` 或可见下划线；中文逐字一致）。文字不稳时先做一轮锁定其余标签的定向换字；仍不稳则保留栅格，交付后经同意走 `fig-pptx` 真文本框。SVG/Typst 仅在用户授权改用矢量后端时使用。
- `fig-pptx`：含中文时 `pick_font.py --cjk` 必须选到带 CJK 的字体（Noto Sans CJK、Source Han、WenQuanYi Micro Hei 或 Droid Sans Fallback），不再先落到 Liberation Sans。文本 `runs` 支持 `subscript` / `superscript`，用 DrawingML `baseline` 写出 F 带下标 θ；run 未单独指定字号时缩到约 65%。
- 版本：包 4.5.0，`fig-draw` 2.4.0，`fig-pptx` 2.0.0。`fig-pptx` 主版本变化是因为不再接受切块再拼回。

### Removed

- 删除把一张图拆成可拼接碎片再拼回去的路径。不再生成图标格子，删除 `fig-pptx/scripts/slice_grid.py`。`layout.json` 的 `icons[]`（含原先的 `frame_part`）会被 `layout_guard.py` 和 `compose_pptx.py` 拒绝。
- 保留的交付仍是一张完整图。图被接受并同意之后，`fig-pptx` 用干净背景加一张完整框架（卡片、箭头、图标都在这张图里），再用真文本框替换栅格文字。源 PNG 不改。
- 同一张图内部的比较分栏、手绘模块构图仍然保留。那是版式，不是切片流水线。内容放不下一张时，分图是另一张完整图。

## [4.4.0] - 2026-10-12

### Changed

- 三个 skill 的对外名称改为 `fig-analyze`、`fig-draw`、`fig-pptx`（原先是 `fig1-analyze`、`fig1-draw`、`fig2pptx`）。
- `fig-pptx` 在接受示意图并要求可编辑 PPT 之后，按背景、框架、图标、文本框四层重画；文字是唯一的文本。源 PNG 不改。结果图的数据点要保持原样时不走这一步。
- 版本：包 4.4.0，`fig-pptx` 1.1.0。文本框字体按源图里的字来选。漫画字用 Comic Neue；没有就安装 `fonts-comic-neue`，不改用另一类字体。
- `fig-draw` 交付后询问要不要做成可编辑 PPT，同意后才交给 `fig-pptx`。

## [4.3.0] - 2026-10-10

### Changed

- 可编辑 PPT 文字从 `fig1-draw` 拆出，单独成为 `fig1-text`。出图只告知可以做；用户接受这张图并要求之后，由 `fig1-text` 用 `scripts/build_overlay.py` 盖住旧字并放原生文本框。
- 版本：包 4.3.0，`fig1-draw` 2.3.0，`fig1-text` 1.0.0。

## [4.2.0] - 2026-10-01

### Changed

- 把 AI 图文字换成可编辑 PPTX 并入 workflow，不新增 skill。交付栅格图时只告知可以做；用户接受这张图并要求之后，才用 `scripts/build_overlay.py` 盖住旧字并放原生文本框。简单几何只有描摹结果对上原像素才收，画面留在底图。
- 版本：包 4.2.0，workflow 2.2.0。
- README、贡献说明和实践文档改成现在的用法：第一次出图先看风格预览；箭头返修不改版式；可编辑 PPT 在用户接受成图之后才做。

## [4.1.0] - 2026-10-01

### Changed

- 第一次出图前必须确认风格。用户未点名风格、也没有要跟随的参考图时，workflow 展示 `references/previews/` 中的 6 张预览并停下；「直接画图」只把 `prompt_review` 设为 `waived`，不代替选风格。
- FigureSpec 增加 `style_selection`（`pending` / `confirmed` / `waived`）。`--render-ready` 拒绝缺字段或 `pending`；`confirmed` 需要非空 `style_preset`，或 `reference-led` 且已有参考图。
- 版本：包 4.1.0，workflow 2.1.0。
- 运行时支持子 agent 时，独立的来源分析、独立的图、以及已完成图的只读复核都要开 worker。每个 worker 的任务包就是它的 spec：已定的科学内容和风格，加上必须按顺序执行的设计检查。风格菜单、单图顺序步骤和最终交付仍留在主 agent。
- 箭头画错时不得改用等大图标条来换端点。这条对所有风格生效，不限于手绘模块风。语义修改必须保住已确认的构图、主区、嵌套层和机制标签；保不住就停下来报告。图计划的「最短」只禁止臆造模块，执行路径上的次要站仍要留下。字数建议不能拿来删掉风格要求的机制行。
- 手绘模块风的区内默认是开放线稿和有来源的机制行，只给真实的一层分组加子卡。编译不得把每个站点收成等大图标；审核把这种图判为风格不符。

## [4.0.0] - 2026-10-01

### Changed

- 5 个 skill 合并为 2 个：
  - `academic-repo-analyzer`、`academic-figure-draft-analyzer`、`academic-figure-architecture-extractor` → `academic-figure-analyzer`（`references/repo.md`、`paper.md`、`reference-figure.md`）
  - `academic-figure-designer` → `academic-figure-workflow`
- 交接格式（SemanticArchitecture@1、FigurePlan@1、ReferenceAnalysis@1、FigureSpec@1、RenderAudit@2）与校验行为不变。
- benchmark 脚本移到仓库根 `scripts/`（`fetch_benchmark_repos.py`、`run_repo_benchmarks.py`、`create_sparse_fixture.py`）。
- 版本：包 4.0.0，workflow 2.0.0，analyzer 1.0.0。
- 从 3.x 升级：

```bash
npx skills remove --global academic-figure-designer academic-repo-analyzer academic-figure-draft-analyzer academic-figure-architecture-extractor
npx skills add Azhi-ss/academic-figure-skills -g --all
```

### Removed

- 删除 `scripts/sync_shared_refs.py` 与跨 skill 的重复副本（风格、色板、审计、缺信息政策改为各自 skill 目录内的唯一副本）。

## [3.3.0] - 2026-10-01

### Added

- workflow 自带由 designer 同步的 `figure-spec.schema.json`、`scripts/validate_figure_spec.py` 与 `scripts/clean_image_metadata.py`，单独安装时 SKILL.md 中的校验与清理命令可直接运行。
- `test_clean_image_metadata.py` 改为 unittest，纳入 `unittest discover`；新增 PNG 文本元数据剥离断言。

### Changed

- FigureSpec 校验器直接读取 `figure-spec.schema.json`（标准库 schema 子集解释器），删除与 schema 重复的手写字段检查；字段形状诊断统一为 `schema.<keyword>`，跨字段、引用与 render-ready 检查不变。
- 移除 legacy 兼容模式与 style profile 别名：未版本化 spec 与 `modern-technical-vector` 等别名直接报错；`--strict-v1` 保留为无操作参数以兼容旧调用。
- `strip_image_metadata()` 返回 `(original_bytes, cleaned_bytes)`，删除恒为 `True` 的 success 位；删除无效的 `--recursive` 参数（目录始终递归）。
- `sync_shared_refs.py` 改为数据驱动的同步计划，删除符号链接防护、原子写入与 Unicode 文件名碰撞检查；`palettes.md` 只同步到 designer 与 workflow。
- `validate_skill_pack.py` 复用 FigureSpec 报告类型与 manifest 解析，改为校验 `docs/prompts/*.spec.json`；legacy benchmark `prompt-spec.json` 不再参与校验。
- 技能版本：designer 2.3.0、workflow 1.8.0、repo-analyzer 1.5.1、draft-analyzer 1.4.1、architecture-extractor 1.3.1；FigureSpec@1 格式不变。

### Fixed

- 示例 `pastel_airy_ui_agentic_bo.spec.json` 的非法 `layout.composition` 与 `authority_boundaries` 形状（示例 spec 此前从未被校验）。
- `modern-technical-vector` 同时是 schema 枚举值和别名的矛盾；README profile 表改用 canonical id `classic-technical`。
- 可信工作区根无法解析时，render-ready 校验不再抛出 `UnboundLocalError`。

### Removed

- `docs/prompts/*.txt`（与 `.spec.json` 的 `prompt` 字段重复）、根目录 `scripts/clean_image_metadata.py`、`docs/codex-image-workflow.md`（workflow 内副本为唯一来源）、`examples/classic-repos/`（并入 `examples/benchmarks/README.md`），以及三个未使用的 `references/palettes.md` 副本。

## [3.2.0] - 2026-09-10

### Added

- 在现有 designer 中加入 construct / diagnose / revise 三个 prompt 模式及明确停止点；prompt-only 不调用 renderer，也不虚构运行路径。
- 提示词设计参考、完整构造/修订模板和本地反馈衍生案例；区分真实用户需求、合成回归场景与尚未验证的历史图片。
- RenderAudit@2：image/spec 原始字节 SHA-256 绑定、独立 spec-validation/image-inspection 状态、完整节点与逐边证据。
- stdlib 审核记录校验器与回归测试：缺边、过期摘要、伪造整体 PASS、未验证项和语义字段不匹配无法通过。程序验证记录而非图像像素。

### Changed

- 移除强制每节点“图标 + 小图 + 公式卡”和固定容器比例；依据科学角色选择必要视觉锚点。
- 将颜色丰富度、内容密度、排版层级分别处理；多 agent 讨论须有真实消息交互证据。
- 明确在科学骨架确认后、布局定稿前融入风格；同步 designer、编译器、模板与 figure worker，复用已选风格并保留仅换风格时的科学约束，不新增确认关卡。
- 局部图像编辑显式保留关键边，并对整张新图重新审核；不沿用上一版的 PASS。
- 统一编译器、模板、workflow 和共享执行/审核文档；FigureSpec@1 保持兼容。designer 2.2.0、workflow 1.7.0。
- 采用 Nuwa 主题提炼方法辅助整理开发经验；交付技能无 Nuwa 运行时依赖。

## [3.1.0] - 2026-08-27

### Added

- Direct Codex `image_gen.imagegen` generation and reference-image editing before compatible skill/MCP fallbacks; internal prompts are not returned when review is waived.
- Reference-aware article, DOI, arXiv, PDF, and figure routing; architecture extraction now records transferable style grammar separately from source-paper content.
- Versioned `FigurePlan@1`, `FigureSpec@1`, `ReferenceAnalysis@1`, and `RenderAudit@1` handoffs.
- Post-generation original-detail inspection with the best current render as the first edit reference, at most two defect-driven targeted edits, preserved revisions, and stable absolute workspace output paths.
- Three canonical surface profiles (`classic-technical`, `pastel-airy-ui`, `illustrated-modular`) plus a separate `reference-led` override mode.
- A formal FigureSpec schema and standard-library validator covering evidence sources, semantic safeguards, connection direction, canonical style profiles, local or recent-conversation references, prompt-review state/hash, trusted-workspace render readiness, symlink-safe references, and workspace-contained outputs.
- Shared-reference synchronization and pack-level validation for frontmatter, manifest versions, style-library copies, and legacy-spec migration warnings.

### Changed

- Replaced mandatory plan/style/prompt gates with conditional review. Explicit direct-generation requests waive prompt review while retaining semantic and render audits.
- Removed module-count-driven palette selection from the workflow; reference grammar, production constraints, and semantic roles now drive visual decisions.
- Prompt transport must use structured tool arguments, standard input, or prompt files rather than shell interpolation.
- Reclassified the legacy real-repository benchmark as a structural/keyword smoke test; it is not evidence of semantic accuracy, render quality, or reference fidelity.
- Reclassified named style files into surface, composition, color/material, accessibility, and print layers; removed venue/domain-to-palette shortcuts and content-inventing decoration defaults.
- Consolidated `academic-figure-prompt-pastel` into the unified `academic-figure-prompt` (v2.0.0) covering all canonical styles (`classic-technical`, `pastel-airy-ui`, `illustrated-modular`, and `reference-led`).
- Standardized all image prompt outputs into **Strict Prose Normalization (Zero Markdown Syntax)** to completely eliminate markdown symbols and floating title banners leaking into diffusion image renders.
- Synchronized published skill metadata: workflow 1.5.0, repo analyzer 1.4.0, paper analyzer 1.3.0, architecture extractor 1.3.0, color expert 1.4.0, unified prompt engine 2.0.0.


## 3.0.0

- Workflow redesigned as conversational figure assistant: two mandatory confirmation gates (Figure Plan → prompt) before image generation.
- Phase 3 image generation: calls `gpt-image-generation` skill (cpa-gpt-image-2) or sensenova MCP when available; falls back to delivering the structured prompt when no image model is reachable.
- Workflow version 1.3.0 → 1.4.0; pack version 2.9.0 → 3.0.0.

## 2.9.0

- Real-repo benchmarks: six public repository clones plus the sparse fixture.
- Vendored `references/` in all skills, fixing broken `../docs/` links after install.
- Generalized repo-analyzer coverage for AI4Science and research code.
- Wired `module_count` and `aspect_ratio` end to end.
- Fixed example and schema drift.

## [2.8.0] - 2026-07-25

### Added
- 🛠 **architecture-extractor**: real `scripts/extract_pdf_figures.py` (pdfimages / PyMuPDF / optional pdftoppm) + size filter report
- 📘 **examples/**: aligned with Palette Decision handoff + JSON figure spec default
- 🗺 **docs/palettes.md**: scene→style family→palette decision guide (figure type / venue / domain / vibe recipes + checklist)


### Changed
- 🧹 **Skill rewrite (writing-great-skills pass)**: slim all 7 `SKILL.md` files; steps + checkable completion criteria; progressive disclosure of reference
- 🎨 **Palette SSOT**: single source of truth in `docs/palettes.md` (12 presets); removed duplicated hex tables from prompt / paper-analyzer / architecture-extractor / color-expert body
- 📐 **academic-figure-prompt**: schema/examples moved to `json-schema.md`; Text Budget + JSON-default kept in skill body
- 🔍 **academic-repo-analyzer**: keyword tables moved to `keywords.md`
- 🧭 **Defaults aligned**: ≥ 4 modules → Nature Blue; else Okabe-Ito (workflow, color-expert, prompt agree)
- 🧾 **architecture-extractor**: removed unverifiable performance claims (≥92%, ≤10s/PDF); scoped as agent-driven analysis with honest tool gaps
- 📝 **Descriptions**: shorter model-facing descriptions; leading words front-loaded
- 📚 **Shared policy**: `docs/missing-info-policy.md` for sparse-input handling
- 🔢 **Pack**: 2.7.0 → 2.8.0; skill versions bumped

### Fixed
- 🐛 Palette count inconsistency across README / color-expert / prompt (9 vs 10 vs 12 vs 13)
- 🐛 README badge version lag (2.5.0 vs manifest)

## [2.7.0] - 2026-05-11

### Changed
- 🔄 **academic-figure-prompt v1.3.0**: JSON spec is now the **default output format** — all framework/architecture/flowchart/module/comparison figures output JSON by default
- 🔄 **academic-figure-prompt**: Old text prompt template demoted to "备选" (fallback, simple scenes only)
- 🔄 **academic-figure-prompt**: Title changed from "学术论文配图提示词生成器" to "学术论文配图 JSON 规范生成器"
- 🔄 **academic-figure-workflow**: Routing updated to reflect JSON-first output
- 🔢 **Pack**: 2.6.0 → 2.7.0

## [2.6.0] - 2026-05-11

### Added
- 📐 **academic-figure-prompt**: JSON Structured Figure Spec output format — `exact_text_to_render`, `relative_position`, `layout_and_content_blocks`, label hierarchy, and `RENDERING_RULES` patterns for precise layout/text control
- 📝 **academic-figure-prompt**: Text Budget principle — per-element word limits (≤5 for titles, ≤3 for labels, ≤2 for pipeline steps) preventing cluttered figures
- 🏷️ **academic-figure-prompt**: Label Hierarchy (Primary/Secondary/Caption) — formulas and parameters go to figure captions, not on-figure
- 🎨 **academic-figure-color-expert**: Nature Blue / Deep Blue Monochrome scheme (#1B3A5C → #2E6B9E → #5BA0D0 → #8EAEC4) — field-validated for 4+ module framework diagrams
- 🎨 **academic-figure-color-expert**: Monochrome vs Polychrome philosophy section — when to use single-hue vs multi-hue

### Changed
- 🔄 **academic-figure-prompt**: Quality checklist rebalanced — "text restraint" replaces "max information density"; "caption separation" replaces "no simplification"
- 🔄 **academic-figure-prompt**: Core philosophy changed from "max information density at all costs" to "labels on figure, details in caption"
- 🔢 **academic-figure-prompt**: v1.1.0 → v1.2.0
- 🔢 **academic-figure-color-expert**: v1.1.0 → v1.2.0

### Fixed
- 🐛 Real-world validation: verbose descriptions in figure specs produce unreadable cluttered output — now prevented by Text Budget + exact_text_to_render pattern

## [2.5.0] - 2026-04-15

### Added
- ✨ **New Skill**: `academic-figure-architecture-extractor` - Extract and analyze architecture diagrams from PDFs, filter invalid images, analyze diagram structure, auto-match color schemes
- 🎨 **Color Schemes**: Added 3 new palettes (12 total):
  - Grayscale Print Friendly - IEEE-recommended, 100% black-and-white compatible
  - Nature/Science Standard - Official top-journal style
  - Biomaterials Cross-Disciplinary - For materials science + AI intersection
- 📚 **Documentation**: Added architecture extraction workflow to README
- 🔧 **Gitignore**: Added `.codex` to ignore list

### Changed
- 🔄 **Workflow**: Updated `academic-figure-workflow` to support architecture extraction stage
- 📝 **README**: Removed eval-team section, added architecture extractor usage examples
- 🔢 **Versioning**: Bumped pack version to `2.5.0`

### Removed
- ❌ **Deprecated**: `academic-skill-eval-team` (per user request)

## [2.4.0] - 2026-04-11

### Added
- **New Skill**: `academic-skill-eval-team` - Multi-agent evaluation team for reviewing a single skill or the whole skill pack before release
- **README**: Added usage entry for skill evaluation workflow

### Changed
- **Versioning**: Bumped pack version in `manifest.json` and `README.md` to `2.4.0`

## [2.3.1] - 2026-04-09

### Added
- 📚 **Documentation**: Added `CONTRIBUTING.md` - Complete contributing guide
- 📚 **Documentation**: Added `docs/academic-references.md` - Academic references and citations
- 📚 **Documentation**: Added `docs/best-practices.md` - 2024-2025 top conference best practices
- 📚 **Examples**: Added `examples/` directory with 4 complete end-to-end workflow examples
  - `01-repo-analyzer-example.md` - Repo analyzer output example
  - `02-paper-analyzer-example.md` - Paper analyzer output example
  - `03-figure-prompt-example.md` - Figure prompt output example
  - `04-end-to-end-workflow.md` - Complete conversation workflow

### Fixed
- 🔧 **Consistency**: Unified copyright holder in LICENSE (Azhi-ss)
- 🔧 **Consistency**: Fixed academic-figure-prompt version in manifest.json (1.0.0 → 1.1.0)
- 🔧 **Documentation**: Updated manifest.json description to reflect 9 palettes

## [2.3.0] - 2026-04-09

### Added
- ✨ **New Skill**: `academic-repo-analyzer` - Analyze ML/DL code repositories to understand what they do, identify model architecture, core algorithms, tech stack, and key innovations. Generates a "quick understanding document" that can be passed to paper-analyzer.
- 📚 **Documentation**: Added example architecture diagram in README
- 🔗 **Workflow**: Complete end-to-end workflow from repo analysis → figure planning → color selection → prompt generation

### Enhanced
- 🎨 **Color Expert**: Extended domain coverage (physics, chemistry, economics, life sciences)
- 📝 **Figure Prompt**: Added quick-start mode with default Okabe-Ito palette
- 🔄 **Paper Analyzer**: Updated to support 9 color schemes and extended domains

### Fixed
- 🔧 **Consistency**: Unified version numbers across all files
- 🔧 **Color Schemes**: Standardized to 9 palettes across all skills
- 🔧 **Manifest**: Fixed repository URL and author information

## [2.2.0] - 2026-04-09

### Added
- 🎨 **New Skill**: `academic-figure-color-expert` - Academic color palette expert with 9 preset schemes plus colorblind-safe design principles
- 📝 **New Skill**: `academic-figure-paper-analyzer` - Analyze academic papers to plan which figures to generate
- 🌈 **Color Schemes**: 9 preset palettes (Okabe-Ito, Blue Monochrome, Warm Earth, Purple-Green, Grayscale, Teal-Coral, ML TopConf Tab10, ML TopConf Colorblind, ML TopConf Deep)

### Enhanced
- 🎯 **Figure Prompt**: Expanded from 8 to 9 color schemes
- 📚 **README**: Complete rewrite with quick-start guide and usage examples

## [2.1.0] - 2026-04-09

### Added
- ✨ **New Skill**: `academic-figure-prompt-pastel` - Modern ML/RL paper-style figures matching ICLR/NeurIPS/ICML 2024-2025 aesthetics
- 🎨 **Pastel Style**: Pure white canvas, white panels with soft shadow, rounded fonts, pastel token squares, pill-shaped labels

### Enhanced
- 📝 **Figure Prompt**: Added cross-reference to pastel style
- 🔗 **Workflow**: Added pastel style as alternative to classic style

## [2.0.0] - 2026-04-09

### Added
- 🚀 **Initial Release**: Complete skill pack for academic figure generation
- ✨ **Core Skill**: `academic-figure-prompt` - Classic style (Okabe-Ito / Nature / CVPR) prompt generation
- 📚 **Documentation**: Full README with installation and usage instructions
- 🔧 **Manifest**: Complete skill registration with trigger phrases

## [1.0.0] - 2026-04-08

### Added
- 🌱 **Prototype**: Initial concept and single skill implementation
