---
name: fig-draw
description: Design evidence-grounded academic paper figures and architecture diagrams; construct, diagnose, or revise prompts, compile FigureSpec v1, and run native or vector rendering with RenderAudit v2. Routes repo/paper/reference inputs to fig-analyze first and editable PowerPoint requests to fig-pptx. 学术论文配图、架构图设计与生图审计。
metadata:
  version: "2.6.0"
  stages: [writing, research, review]
---

# fig-draw

将科学证据与所选视觉语法编译为可验收的学术配图与本地产物。设计、提示词编译、渲染执行与审图均以本 skill 为单一入口。

## 按请求选择模式与停止点

| 用户意图 | 模式 | 交付与停止点 |
|---|---|---|
| 构造画图提示词 / 只写 prompt | construct | 设计简报与完整英文 prompt、待核实项；**停止，不生图** |
| 检查或诊断已有 prompt | diagnose | 问题、后果、最小修正与保留含义；**只读，不改文件也不生图** |
| 按反馈修改 prompt | revise | 改动清单、保留清单与完整新 prompt；只改提示词时**停止，不生图** |
| 生成图片 / 修改现有成图 | construct 或 revise + render | 校验 `FigureSpec@1` → 生图 → 原图分辨率目检与 `RenderAudit@2` |
| 只咨询配色或风格 | Palette Decision | 读 `references/palettes.md`，输出色板与绑定理由；**停止，不生图** |
| 把已接受成图转为可编辑 PPT | 移交 `fig-pptx` | 本 skill 不拆层、不组装 `.pptx` |

> 「直接画图」「不用返回 prompt」仅将 `prompt_review` 设为 `waived`（不向用户展示内部 prompt），**不代替风格确认**。

## 按需读取

只在当前阶段需要时读取对应参考文档：

- 构造、诊断、修订决策与反馈拆解 → `references/prompt-design-logic.md`
- 提示词编译顺序、字形规则与可填充样板 → `references/json-to-prompt.md`
- 实际渲染结构契约 → `json-schema.md` 与 `figure-spec.schema.json`
- 视觉锚点与角色映射 → `references/architecture-icons.md`
- 首次出图风格预览菜单 → `references/style-catalog.md` 与 `references/previews/`
- 色板与风格库 → `references/palettes.md`、`references/styles/`
- 会话原生生图与参考图参数契约 → `references/codex-image-workflow.md`
- Nano Banana 3（透明底、拆图层、分层 SVG、无损掩码精修与 8K 超分） → `references/nano-banana-3.md` 与 `scripts/nano_banana.py`
- 确定性矢量后端（HTML/SVG、Typst） → `references/vector-backends.md`
- 成图验收协议（每次生图或改图必读） → `references/render-audit.md`

证据缺失时标为 `推断` 或 `待确认`，用占位符代替编造的模块、维度或指标；没有任何可用来源时停止，并列出最少需补充的材料。

## 按输入内容路由

不要把 URL 默认当成代码仓库，先查验内容再路由：

| 输入类型 | 路由 | 执行方式 |
|---|---|---|
| 用户已给出明确节点与连线 | 本 skill（Passthrough） | 跳过 `fig-analyze`，记为 `user_instruction`，直接设计并编译 |
| 笔记、大纲或早期草稿 | `../fig-analyze/SKILL.md` | 草稿快速通道：只规划 Figure 1 主框架 |
| 完整手稿（MD / LaTeX / PDF / 论文 URL） | `../fig-analyze/SKILL.md` | 完整多图规划与主张核验 |
| 本地仓库路径或代码仓库 URL | `../fig-analyze/SKILL.md` | 提取科学架构图，过滤 DataLoader/Trainer/Logger 等工程脚手架 |
| 论文 + 仓库同时提供 | `../fig-analyze/SKILL.md` | 论文定叙事与拓扑，仓库仅核验参数、维度与真实执行方向 |
| 外部风格参考图 / PDF 抽图 | `../fig-analyze/SKILL.md` | 提取可迁移 `style_grammar`，与新方法内容严格隔离 |
| 已有成图需要局部修改 | 本 skill（revise） | 保留已定科学与构图，仅应用指定 Delta |

若运行环境未安装 `fig-analyze`，执行最小等价证据提取并标注降级路径。

## 设计与风格门禁

按依赖顺序做设计决策（内部产物 `FigurePlan@1` 与 `FigureSpec@1` 仅在需要或用户要求时展示）：

1. **读者问题与证据骨架**：写出一句读者问题与有据答案；提取稳定 `snake_case` 组件 ID、`typed connections`（区分 `executed / advisory / feedback / persistence / exception`）、权限边界与 `forbidden_connections`。无证据机制不以“丰富画面”为由加入。通用工程脚手架（如 `DataLoader`、`Trainer`、`Logger`、`ConfigParser`、`Checkpoint`、`DeviceManager`，除非论文核心贡献即为训练或系统基础设施）必须彻底剔除：既不建为组件，也不写入 `visible_text`、`caption_notes` 或渲染 `prompt` 中点名否定，防止生图模型因词元关注而将脚手架类名画进画面。
2. **首次出图风格门禁（布局定稿前执行）**：
   - 未点名风格且无参考图：读取 `references/style-catalog.md`，向用户展示 `references/previews/` 下全部 6 张预览图与一行特征后**立即停止**，不调用生图工具。后续若用户只补充修改内容而未选风格，保持 `style_selection: pending`。
   - 用户已点名风格或 profile：写入 `style_preset` 与规范 `style_profile`，设 `style_selection: confirmed` 并继续。
   - 用户明确提供风格参考图：设 `style_profile: reference-led`、`style_selection: confirmed`，不弹风格菜单；在 `style_grammar` 中如实保留参考图观察到的构图、线型、填色与插画粒度（`reference-led` 不等于自动手绘风），不复制参考图的标签、数值或拓扑。在 `prompt` 中仅用正向可观察几何描述该风格（如纯白画布、单色正交细线、直角矩形），将排斥风格留在 `negative_constraints` 中，不在 `prompt` 正文点名 `hand-drawn`、`cartoon`、`comic`、`robot` 等无关风格词。
   - 用户明确说「用默认 / 你来挑」：设 `style_selection: waived`；业务方案或机制说明图默认用 `pastel-airy-ui`（现代柔彩空气风），仅当内容明确为精确张量流或网络拓扑顶会正文图时用 `classic-technical`（现代前沿技术框线风）。
   - 修改现有图、只改颜色或只改局部箭头时不重开风格菜单。
3. **联合风格设计构图与锚点**：按所选风格分配阅读顺序、主区与连线通道；仅在表达真实层级时使用一层子卡，保持主区比例、非对称结构与机制行，不把任何风格收成等大图标条。
4. **闭合连线与可见文字**：闭合全部边的端点、方向与线型，明确禁止的快捷连线；确定 `visible_text` 闭集合，将长参数说明与解释句移入 `caption_notes`。色相绑定语义职责而非代码目录数，关键区分采用颜色加线型/形状双编码。
5. **编译渲染指令**：按 `references/json-to-prompt.md` 的六段顺序编译唯一紧凑英文自然语言 `prompt`（零 Markdown 标题/加粗/列表）。可见数学符号按**画布印刷字形**描述（如 `italic F with subscript θ` 或规范 Unicode），禁止把 `F_{\theta}`、`x_{t+1}`、可见下划线或反斜杠命令写进 `visible_text` 与 `prompt`；中文必须逐字一致。默认不在画布顶部加全局横幅标题。正反向分离：排斥项统一写入结构化字段 `negative_constraints` / `must_not_claim`，`prompt` 正文只写需要出现的科学对象与正向视觉语法，不把无关风格词（如 `comic`、`cartoon`、`hand-drawn`、`robot`）或已剔除的工程脚手架类名写进 `prompt`。

## 渲染前契约与后端选择

`prompt_review` 决定提示词可见性与渲染放行条件：
- `requested`：展示当前内部 `prompt` 后**停止**。
- `confirmed`：计算当前 UTF-8 `prompt` 的小写 SHA-256 写入 `prompt_reviewed_sha256`；提示词改动后须重置为 `requested`。
- `waived`：省略 `prompt_reviewed_sha256`，仅作内部工具参数，交付与异常回退中均不得泄露给用户。

立即调用任何渲染器前，先从运行时上下文取得可信工作区根目录（不可从 `FigureSpec` 反推），执行硬校验：

```bash
python3 <fig-draw>/scripts/validate_figure_spec.py --render-ready \
  --workspace-root <trusted-actual-root> <spec.json>
```

校验失败、`style_selection` 缺失或为 `pending`、或本地参考图与对话瞬态引用混用时，严禁渲染。

按运行时能力依次选择渲染后端：
1. **原生图像工具**：调用当前会话暴露的生图/编辑接口（如 Codex `image_gen.imagegen` / `image_gen__imagegen`、Antigravity `image-generator` 或兼容 MCP）。输入参数规范见 `references/codex-image-workflow.md`。
2. **Nano Banana 3 适配器或本地 API CLI**：当目标环境为 `gemini-nano-banana-3`（或用户要求透明底 `background: transparent`、`task: svg_layering`、3–6 层 RGBA 拆图层、局部二值掩码精修、两阶段 `1K/2K -> 4K/8K` 超分）时，使用 `scripts/nano_banana.py` 编译 `v1beta` 请求包、生成无损 PNG 掩码或规划印刷 DPI（详见 `references/nano-banana-3.md`）；禁止把 `prompt` 拼接进 shell 字符串。
3. **确定性矢量后端**：当用户授权或要求针对公式密集、精确张量框线或实测图表切换矢量渲染时，按 `references/vector-backends.md` 使用 HTML/CSS+SVG 或 Typst 导出高分 PNG 与矢量稿，再走相同审图闭环。

当前环境无可用渲染器时，将已通过校验的 `FigureSpec@1` 留在工作区并如实说明不可渲染（`waived` 时隐去 `prompt`）。将所有产物保存至工作区内绝对路径 `output_path` 并保留 `r0/r1/r2` 修订。

## 审图、局部返修与交付

每次生成或编辑后，先运行自动化初始化脚本剥离图片元数据并生成精确绑定哈希与全量节点/边账本的 `RenderAudit@2` 骨架：

```bash
python3 <fig-draw>/scripts/init_render_audit.py \
  --spec <spec.json> --image <image.png> --out <audit.json> \
  --revision r0 --edits-used 0 --clean-metadata --workspace-root <trusted-actual-root>
```

随后以原始分辨率（如 `view_image` original detail）核验全图：检查全部节点、边（含未修改区与禁止快捷边）、印刷体文字字形、背景纯度与风格保真，将观察证据写入 `<audit.json>`，再跑完整性校验：

```bash
python3 <fig-draw>/scripts/validate_render_audit.py \
  --spec <spec.json> --image <image.png> <audit.json>
```

- **未通过且额度未满（首图后最多 2 轮语义返修；瞬态传输失败重试 1 次不占额度）**：以当前最佳图作第一参考图做定向局部编辑，明确列出观察缺陷、精确修法、要保留的构图与全部关键边。若仅文字不稳，做 1 轮只改字的锁定编辑；仍不稳则保留最佳栅格图并诚实报告残留文字缺陷，交付后经用户同意再走 `fig-pptx` 真文本框替换，不强行重绘或切成小块拼图。
- **通过或用尽额度后交付**：确认最终文件已完成元数据清理与最终字节绑定审计，返回工作区内可点击的绝对路径（不使用 `file://`，不泄露 `waived` 的 `prompt`）与简明摘要。
- **交付后询问 PPT**：询问用户是否将该图做成可编辑 PPT，然后**停止等待回答**；同意后再交给 `fig-pptx`，不满意则先继续修图。

## 子 Agent 委派边界

运行时支持子 agent 时，按 `prompts/figure-worker.md` 填妥完整任务包后派发：
- **派发 worker**：互不相关的来源分析（`evidence_analysis`）、彼此独立的图（`spec_only` / `render`）、已完成图的只读复核。
- **留在主 agent**：首图风格菜单、单张图的连续设计/生图/审图闭环、现有图的定向局部修改、跨图术语与风格一致性以及最终交付。
- 不支持子 agent 的环境由主 agent 顺序完成相同步骤。
