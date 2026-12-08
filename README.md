# Academic Figure Skills

**简体中文** | [English](README_EN.md)

![Version](https://img.shields.io/badge/version-4.8.0-blue)
![License](https://img.shields.io/badge/License-MIT-green)
![Stars](https://img.shields.io/github/stars/Azhi-ss/academic-figure-skills?style=social)

**Academic paper figure skills for Claude Code, Cursor, Codex & Gemini CLI.**  
AI 驱动的学术论文配图技能包：看材料 → 第一次出图前选定风格 → 设计并生图 → 对照原图检查。图交出去之后，会问你要不要把这张示意图做成可编辑 PPT。你同意之后，`fig-pptx` 才做：干净背景、一张完整的透明框架，文字是真文本框。不把图切成格子再拼回去。

> **是什么？** 3 个可独立安装的 agent skill。`fig-analyze` 看仓库、论文、草稿和参考图。`fig-draw` 定风格、写规格、生图、检查。交付后会问要不要做成可编辑 PPT，你同意之后 `fig-pptx` 才做。第一次出图若还没点名风格、也没有要跟随的参考图，会先展示 6 张预览并停下。「直接画」只跳过提示词展示，不代替选风格。三个画面是 `classic-technical`、`pastel-airy-ui`、`illustrated-modular`；`reference-led` 是照着你给的参考图走，不会自动变成手绘风。互不相关的来源或互不相关的图可以分开做；一张图从设计画到检查仍由同一次流程做完。

**3 skills · 3 core style profiles · native Codex rendering · reference-aware revision** · Install: `npx skills add Azhi-ss/academic-figure-skills -g --all`


## 快速开始（30 秒）

```bash
# 全局安装全部技能（推荐）
npx skills add Azhi-ss/academic-figure-skills -g --all
```

然后对 agent 说：

1. `"分析这个仓库再出图。还没定风格就先给我看预览，选定后再画，不用展示 prompt"`
2. `"参考这篇论文 Figure 2 的画法重画我的框架；保留风格，不复制内容"`

先看有哪些 skill（不安装）：

```bash
npx skills add Azhi-ss/academic-figure-skills -l
```

## 构造、诊断与修订画图提示词

直接调用 `fig-draw`，不另建第二套 prompt 编译器：

| 你可以这样说 | 交付 |
|---|---|
| “根据这些机制构造英文画图 prompt，先不要生图” | 设计简报、完整 prompt、待核实项 |
| “诊断这个 prompt 为什么容易画乱，不改文件” | 问题位置、影响和最小修正建议 |
| “颜色丰富一些，但节点、文字、连线不动，修改 prompt” | 改动与保留清单、完整新 prompt |
| “按照这个 prompt 直接画图，不用返回提示词” | 校验后的内部 prompt、图片和逐版本审核 |

设计顺序是：读者要看懂什么 → 有证据的结构 → 选定风格或参考图 → 再定布局、锚点和文字 → 把每条边写死 → 出图 → 对照原图检查。风格在布局定稿前就定下，不是写完提示词后补一句形容词。已经选过的风格直接沿用，改图时不再弹菜单。箭头画错时只改端点，不把已定的主区和机制行收成一排等大图标。手绘角色、公式卡和微型图都可以用，但不是每个格子都必须有。多 agent 讨论必须来自材料里的真实交互。

具体见 [提示词设计逻辑](fig-draw/references/prompt-design-logic.md)、[规范编译器与可填充样板](fig-draw/references/json-to-prompt.md) 和 [矢量后端](fig-draw/references/vector-backends.md)。本次提炼参考 Nuwa 的主题框架方法；成品技能没有 Nuwa 运行时依赖。

### 审核记录与图片正确性分开

新 RenderAudit v2 将记录绑定到实际 image/spec SHA-256，并逐节点、逐边记录 `pass / fail / unverified`。可使用 `init_render_audit.py --clean-metadata` 一键去元数据并生成全量节点/边账本骨架，再目检填表并用校验器验证：

```bash
python3 fig-draw/scripts/init_render_audit.py \
  --spec figure.spec.json --image figure.png --out figure.audit.json --clean-metadata
python3 fig-draw/scripts/validate_render_audit.py \
  --spec figure.spec.json --image figure.png figure.audit.json
```

返回码：0 是记录完整且全部断言通过；1 是记录有效但未通过验收；2 是记录缺项、版本绑定不符或状态矛盾。它不能看图，不能证明审核者的断言真实；FigureSpec 校验与记录校验都不能代替实际图片目检。旧 v1 审核只保留为历史，新图重新生成 v2 审核。

## 顶会级配图风格全景展示 (Style Showcase Gallery)

本技能包内置多种面向学术论文的标准化配图风格。所有提示词均归一化为**结构化紧凑段落（Compact Prose）**，严禁 Markdown 字符泄漏。默认不在画布顶部重复论文 caption；当用户或参考图明确要求时，可保留一个短小、非横幅式的总标题：

<table>
<tr>
<td align="center" width="50%">
<img src="docs/gallery/modern_technical_vector_deepseek_mla.jpg" alt="现代前沿技术框线风" />
<br/><b>现代前沿技术框线风 (Modern Technical Vector)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2412.19437">DeepSeek-V3 (arXiv:2412.19437)</a> Fig 2 MLA & MoE</sub>
<br/><sub><b>核心特征：</b>彩色张量维度条 ($h_t, c_t^{KV}$)、Attention 多层热力图矩阵、Top-K 门控概率柱状图、微米级正交走线</sub>
<br/><sub><a href="docs/prompts/modern_technical_vector_deepseek_mla.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
<td align="center" width="50%">
<img src="docs/gallery/illustrated_modular_agentic_matribo.jpg" alt="Agentic-MatriBO 编辑插画架构图：Evidence-guided adaptation、Harnessed execution & observation 与 Reflection & research memory 三分区闭环" title="Agentic-MatriBO：证据引导策略适应、确定性候选决策执行与回溯研究记忆闭环" />
<br/><b>编辑手绘模块风 (Illustrated Modular)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2610.17832">Agentic-MatriBO (arXiv:2610.17832)</a> Fig 1（分区参考：<a href="https://arxiv.org/abs/2606.06473">MLEvolve</a> Fig 1–2）</sub>
<br/><sub><b>核心特征：</b>左一右二柔雾粉彩语义区、≥60% 无边框悬浮微场景（漏斗筛球、效用置信曲线、多维热力矩阵、图谱记录本）、深靛蓝墨线与硬边确定性关卡、端正无衬线三级字重与单一白脸策略机器人气泡</sub>
<br/><sub><a href="docs/prompts/illustrated_modular_agentic_matribo.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
</tr>
<tr>
<td align="center" width="50%">
<img src="docs/gallery/pastel_airy_ui_agentic_bo.jpg" alt="现代柔彩空气风" />
<br/><b>现代柔彩空气风 (Pastel Airy UI / Modern Pastel Airy)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2608.00316">Brunzema et al. (arXiv:2608.00316)</a> Fig 1 / <a href="https://arxiv.org/abs/2405.15793">SWE-agent (ICML 2024)</a> Fig 2</sub>
<br/><sub><b>核心特征：</b>纯白高留白画布、柔杏数学代理卡片、柔雾冰蓝 Agent 中枢、深灰高对比评估锚点、虚线作用域容器与叠层演进上下文</sub>
<br/><sub><a href="docs/prompts/pastel_airy_ui_agentic_bo.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
<td align="center" width="50%">
<img src="docs/gallery/contrast_ablation_kan.jpg" alt="对比消融实验风" />
<br/><b>对比消融实验风 (Purple-Green Contrast & Ablation)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2404.19756">KAN (arXiv:2404.19756)</a> Fig 1 / <a href="https://arxiv.org/abs/2405.14734">SimPO (arXiv:2405.14734)</a> Fig 1</sub>
<br/><sub><b>核心特征：</b>左右高对比分栏、Baseline 固定权重 vs Ours 边上可学习 B-样条非线性曲线 $\phi(x)$ 与节点纯求和 $\sum$</sub>
<br/><sub><a href="docs/prompts/contrast_ablation_kan.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
</tr>
<tr>
<td align="center" width="50%">
<img src="docs/gallery/paired_semantic_zones_dash.jpg" alt="有色语义分区图示风" />
<br/><b>有色语义分区图示风 (Paired Semantic Zones)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2608.00641">DASH (arXiv:2608.00641)</a> Fig 1 / Agentic-MatriBO Fig 1</sub>
<br/><sub><b>核心特征：</b>蜜桃/薄荷/薰衣草 Paired Tokens、2px 同色暗边框、清晰色区语义绑定与闭环数据流</sub>
<br/><sub><a href="docs/prompts/paired_semantic_zones_dash.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
<td align="center" width="50%">
<img src="docs/gallery/dual_fidelity_loop_labo.jpg" alt="双保真度引导闭环风" />
<br/><b>双保真度引导闭环风 (Dual-Fidelity Loop & Bayesian Optimization)</b>
<br/><sub><b>对标论文：</b><a href="https://arxiv.org/abs/2605.22054">LABO (arXiv:2605.22054)</a> Fig 1 Prior-Guided Initialization & Optimization Loop</sub>
<br/><sub><b>核心特征：</b>上下双宏观容器、双保真度色彩配对（珊瑚红真机实验/残差 vs 板岩蓝大模型代理）、门禁判定菱形 $p_\Delta(x^*) < \tau?$、3D 高斯过程响应曲面与极值搜索闭环</sub>
<br/><sub><a href="docs/prompts/dual_fidelity_loop_labo.spec.json">📄 查看实测 FigureSpec 与提示词</a></sub>
</td>
</tr>
</table>

旧版真实仓库基准覆盖 [stable-diffusion / nanoGPT / ESM / AlphaFold / GraphCast / transformers / CycleGAN / NeRF / DETR / Whisper + sparse fixture](examples/benchmarks/README.md)。它是结构与关键词 smoke test，只检查分析文档的基本形状；**不代表语义正确率，也不是图像质量、风格还原或 RenderAudit 的证据**。

## 技能列表

| 技能 | 功能 | 触发词示例 |
|-----|------|-----------|
| **fig-draw** | 风格、配色与 prompt 构造/诊断/修订，FigureSpec、原生生图、审图与定向修图；仓库、论文、草稿或参考图先交给 fig-analyze | 设计论文配图、构造画图提示词、完整论文配图工作流、使用 Codex 生图 |
| **fig-analyze** | 分析仓库、论文草稿与参考图，产出 SemanticArchitecture@1、FigurePlan@1、ReferenceAnalysis@1；不写 prompt、不生图 | 分析代码仓库、分析草稿配图、提取论文架构图 |
| **fig-pptx** | 接受示意图后，用本地 OCR + 确定性背景抹字、整张无字底图和原生文本框做成可编辑 PPTX 与混合矢量 SVG/PDF；不切图再拼接；不改源 PNG | 把 AI 图做成可编辑 PPTX、把论文图转成可编辑 SVG、fig-pptx |

`fig-pptx` 单独安装就能跑，参考和脚本都在技能目录里，运行输出统一写在工作区 `.fig-pptx/<run-id>/`。流程与 `layout.json` 规范见 [fig-pptx/references/layers.md](fig-pptx/references/layers.md)。默认零生图调用链路：`pick_font.py` 选字体（无 `fc-list` 时直扫系统字体目录，含中文加 `--cjk`）→ `ocr_erase.py` 本地 OCR 提取坐标与文本、对齐 `FigureSpec`、自动标记疑似公式框 `needs_review` 并确定性抹字产出 `clean.png`（复杂纹理底可回退 `probe_palette.py` + `chroma_key.py` + `detect_text_boxes.py`）→ `layout_guard.py --strict` 校验坐标 → `compose_pptx.py`（支持纯标准库免依赖直出 `.pptx`）与 `compose_svg.py`（同源导出 `.svg` / 矢量文字 `.pdf`）。macOS 零第三方依赖开箱即跑；Linux/Windows 推荐 `uv run --with rapidocr,onnxruntime,pillow,numpy,python-pptx python3 ...`。

## 完整工作流

你把仓库、论文、链接、参考图，或已经说清的结构交给它。材料需要核对时先分析；结构已经由你说清时直接设计。

第一次出图有一道固定停点：还没点名风格、也没有「就照这张图」的参考时，先看 6 张预览，等你选完再画。你说「直接画」只表示不用看提示词。科学内容还有会改变图意的缺口，或者你要求先看方案时，也会停下来问。

```
材料或你口述的结构
        ↓
需要时先分析
        ↓
第一次出图：看 6 张风格预览，等你选定
（已点名风格，或给出要跟随的参考图，则跳过）
        ↓
写成规格并校验 → 生图
        ↓
对照原图检查 → 最多改两轮
（不把图收成等大图标条）
        ↓
把图交给你，并询问要不要做成可编辑 PPT
        ↓
你同意之后，fig-pptx 才做成可编辑 PPT
（要改图就先改，改完再问）
```

参考图可以交给生图工具。匹配的是构图、笔触、分区、字体和强调方式，不复制原图的文字、拓扑和结论。几张互不相关的图可以分开做；一张图的设计、出图和检查不拆开。

### Codex 直接生成与返修

在 Codex 中，workflow 优先直接调用当前会话暴露的
`image_gen.imagegen`（部分运行时显示为 `image_gen__imagegen`）。`prompt` 只是
内部工具参数；用户说“直接画 / 不要返回 prompt”时，不会把它返给用户复制。

返修对着当前这张图改已看见的问题，不换一套更简单的版式：

1. 以 original detail 查看当前最佳版本并生成绑定 image/spec 哈希的 RenderAudit v2；
2. 将该图作为 `referenced_image_paths` 的第一张图；
3. 只描述已观察缺陷、精确修复与必须保持的正确区域；
4. 保存 `r0/r1/r2` 版本，每次编辑后重新查看与审计；
5. 首图后最多两轮语义返修，瞬态传输重试不占额度。

可见文字按画面上应出现的字形来写（例如“斜体 F 带下标 θ”），不要把 `F_{\theta}` 或可见下划线画进图里；中文必须逐字一致。若文字一次定向修复后仍不稳，再做一轮只改文字、并锁定其余标签的编辑，不要整图重画。若仍不稳，保留最好的栅格图，说明残留文字问题；图交出去并得到同意后，交给 [fig-pptx](fig-pptx/SKILL.md) 用真文本框替换。PPT 的图片层是一张完整示意图，不要切成格子再拼回去。SVG、drawio、Typst 只在你授权改用矢量后端时使用，通常针对密集公式、表格或实测曲线。源 PNG 不改。结果图的数据点要保持原样时不要走 PPT 这一步。

## 三个 surface profile + reference-led 模式

| profile | 核心视觉特征 | 适用场景 |
|---|---|---|
| **pastel-airy-ui** | 白底、柔彩卡片、轻阴影或浅分层；色在 token/pill/曲线上 | **推荐默认**：业务方案机制图、克制演示 PPT、token flow。不要收成细黑线框稿 |
| **classic-technical** | 精确节点/边、克制线条、明确拓扑；可搭配 Okabe-Ito、蓝调或灰度 | 精确张量、网络拓扑、需要印刷线条的顶会正文图；不是业务演示默认 |
| **illustrated-modular** | 柔彩不等大语义区、≥60% 无边框悬浮微场景、深靛蓝墨线与硬边确定性白卡、端正无衬线三级字重 | 用户明确要求编辑插画或叙事闭环图时；不是默认 |
| **reference-led** | 直接保留参考图观察到的构图、表面、笔触与强调语法；可落在前三类任一类或其相干组合 | 用户提供参考图且 preset 不能忠实概括时 |

不知道从哪开始时直接说：

- `帮我从仓库到配图走一遍`
- `完整论文配图工作流`
- `which skill should I use first`

## 安装

### 方式 1：npx skills（推荐）

仓库已公开，`npx skills` 从 GitHub 拉取；**push 到 `main` 即更新分发**，无需 npm publish。

```bash
# 全局安装全部 skill（推荐）
npx skills add Azhi-ss/academic-figure-skills -g --all

# 仅列出仓库内 skill（不安装）
npx skills add Azhi-ss/academic-figure-skills -l

# 只装其中一个
npx skills add Azhi-ss/academic-figure-skills -g -s fig-draw -y

# 更新到 main 最新
npx skills update Azhi-ss/academic-figure-skills -g -y

# 查看已安装
npx skills list -g
```

也可用完整 URL：

```bash
npx skills add https://github.com/Azhi-ss/academic-figure-skills -g --all
```

发现页（skills.sh）：搜索 `academic-figure-skills` 或 owner `azhi-ss`。

### 方式 2：手动（开发调试）

```bash
git clone https://github.com/Azhi-ss/academic-figure-skills.git
# 将各个 skill 目录链到 agent skills 路径，例如：
# ln -s "$PWD/fig-draw" ~/.claude/skills/fig-draw
```

更推荐始终用 `npx skills add`，避免把整个 monorepo 误拷进 skills 目录。

## 从 3.x 升级

旧的 `academic-figure-designer`、`academic-repo-analyzer`、`academic-figure-draft-analyzer`、`academic-figure-architecture-extractor` 已并入现在的 `fig-draw` 与 `fig-analyze`。先卸掉旧 skill，再安装当前包：

```bash
npx skills remove --global academic-figure-designer academic-repo-analyzer academic-figure-draft-analyzer academic-figure-architecture-extractor
npx skills add Azhi-ss/academic-figure-skills -g --all
```

## 使用示例

```
# 场景 1: 从代码仓库出图
You: 分析这个仓库并直接生图，不要展示 prompt
AI:  [先看仓库 → 若你还没选风格，展示 6 张预览并停下
      → 你选定后写规格、校验、生图、对照原图检查
      → 把图交给你，并询问要不要做成可编辑 PPT]
```

```
# 场景 2: 用论文图作风格参考
You: 参考这个 arXiv 页面 Figure 2 的画法，重画我的框架，不复制内容
AI:  [解析论文 URL 与原图 → ReferenceAnalysis v1 → style grammar
      → reference-conditioned generation]
```

```
# 场景 3: 基于首图做定向修订
You: 保持布局，只修复乱码、透明背景和多余节点
AI:  [view_image(original) → RenderAudit v2 → 当前最佳图作第一引用
      → targeted image edit → 再审计；最多两轮]
```

## 风格 profile 与配色变量

单一事实源：[`fig-draw/references/styles/`](fig-draw/references/styles/) 与 [`fig-draw/references/palettes.md`](fig-draw/references/palettes.md)。[`docs/styles.md`](docs/styles.md) 仍是风格总览。

内置样式文件可以提供更细的变体；workflow 先选择三个 surface profile，必要时再启用 `reference-led` 覆盖模式：

| profile | 何时用 | 核心表现 | 对标代表论文 |
|--------|--------|---------|---|
| **classic-technical**<br>*(现代前沿技术框线风 / Modern Technical Vector)* | 深度学习大模型架构、算法张量流、精确技术拓扑与顶会工程架构 | 彩色张量条、多层注意力热力图、门控概率柱状图、正交微米走线 | **DeepSeek-V3** (2024) Fig 2<br>**DiT** (ICCV 2023) Fig 2<br>**Mamba** (ICML 2024) Fig 1 |
| **illustrated-modular** | 科学工作流、AI4Science、多智能体闭环、需要图示化叙事 | 柔彩不等大色区、≥60% 无边框开放微场景、深靛蓝墨线与硬边确定性关卡、端正无衬线三级字重 | **Agentic-MatriBO** (arXiv:2610.17832) Fig 1<br>**MLEvolve** (2026) Fig 1–2（分区参考） |
| **pastel-airy-ui** | LLM Token 流、Agent 交互界面、概念决策循环 | 纯白浮动卡片、CLI 终端仿真视窗、悬浮柔彩 Token/Pill、高留白比率 | **SWE-agent** (ICML 2024) Fig 2<br>**ReAct** (ICLR 2023) Fig 1<br>**Reflexion** (NeurIPS 2023) Fig 1 |
| **reference-led** | 用户给出参考图且其语法不应被 preset 覆盖 | 如实继承观察到的 surface/composition，不自动转成手绘柔彩 | 用户提供的任意顶刊/顶会论文原图 |

内容关系、用户偏好、参考图、可访问性与黑白印刷配方见 [`fig-draw/references/palettes.md`](fig-draw/references/palettes.md) 的 **Scene → palette decision**。venue/domain 名称本身不选择颜色。

| 经典配色方案 | 适用场景 |
|-----|---------|
| Okabe-Ito | 默认分类色起点；需结合形状/线型并按实际背景验证 |
| Nature Blue | 需要单色层级、打印稳定或用户明确偏好时 |
| Blue Monochrome | 模块详解、灰度友好 |
| Warm Earth | 用户/参考明确要求的暖土色语法 |
| Purple-Green | 两类对比或消融；不得默认某色代表 ours |
| Grayscale | 纯灰度 |
| Teal-Coral | 用户/参考明确要求的两类冷暖对比 |
| ML TopConf Tab10 | 对齐 Matplotlib 实验色 |
| ML TopConf Colorblind | colorblind-aware 起点，仍需双重编码与实图校验 |
| ML TopConf Deep | 多面板消融 |
| Print-Safe Gray | 严格黑白印刷 |
| Journal Standard | 经验证确需较多类别色的图；不由期刊名触发 |

决策顺序：`用户要求 → 参考图 style grammar → 生产约束 → 语义角色 → 安全默认`。模块数量本身不触发某个色板。

## 文档与资源

| 文档 | 说明 |
|-----|------|
| **[fig-draw/references/palettes.md](fig-draw/references/palettes.md)** | 12 套经典 preset、I1 paired semantic tokens 与四种路由模式 |
| **[docs/styles.md](docs/styles.md)** | 风格总览；定义文件在 `fig-draw/references/styles/` |
| **[fig-draw/references/nano-banana-3.md](fig-draw/references/nano-banana-3.md)** | Nano Banana 3（`v1beta`）透明底 RGBA、拆图层、分层 SVG、二值掩码与 8K 超分工作流 |
| **[fig-draw/references/vector-backends.md](fig-draw/references/vector-backends.md)** | 确定性矢量后端（HTML/CSS+SVG 与 Typst）执行规范 |
| **[fig-draw/references/codex-image-workflow.md](fig-draw/references/codex-image-workflow.md)** | 会话原生图像工具参数、参考图编辑与安全调用 |
| **[fig-draw/references/render-audit.md](fig-draw/references/render-audit.md)** | RenderAudit v2：图片/spec 绑定、逐边检查与定向修订 |
| **[fig-analyze/references/missing-info-policy.md](fig-analyze/references/missing-info-policy.md)** | 缺信息时的统一策略 |
| **[CHANGELOG.md](CHANGELOG.md)** | 版本历史 |
| **[CONTRIBUTING.md](CONTRIBUTING.md)** | 贡献指南 |
| **[docs/academic-references.md](docs/academic-references.md)** | 学术引用 |
| **[fig-pptx/SKILL.md](fig-pptx/SKILL.md)** | 可编辑 PPT 的入口 |
| **[fig-pptx/references/layers.md](fig-pptx/references/layers.md)** | 背景、整张框架、真文本框；出图提示词、字体和 layout 字段 |
| **[fig-pptx/scripts/](fig-pptx/scripts/)** | 探色、跨平台选字体、自动框定位、抠图、坐标校验、合成 |
| **[docs/best-practices.md](docs/best-practices.md)** | 参考驱动、可读性与生成后审计实践 |
| **[examples/](examples/)** | 端到端 handoff 示例 |

## 常见问题 FAQ

### Q: 生成的是英文还是中文？
A: 给图片模型的 JSON / prompt 用英文；对用户的说明可用中文。

### Q: 默认 JSON 还是纯文本 prompt？
A: 所有路径都先形成可校验的 FigureSpec/渲染包；`classic-technical` 的拓扑约束更强，`pastel-airy-ui` 和 `illustrated-modular` 额外描述 surface/illustration grammar。prompt 是内部渲染输入，只有用户明确索要时才展示；出图后仍必须执行 RenderAudit。

### Q: 三个风格 profile 怎么选？
A: 业务方案机制图、给业务方看的克制演示，推荐 `pastel-airy-ui`（现代柔彩空气风）；用户说「用默认 / 代选」时也先按这条，除非内容明显是精确张量或网络拓扑的顶会正文图，才用 `classic-technical`。`illustrated-modular` 只在明确要求手绘或编辑式叙事时使用。有参考图时先分析其真实语法；只有 preset 无法忠实概括时才用 `reference-led`，且不会自动变成 illustrated modular。六个风格目录都保留，第一次未点名时仍先看预览再选。

### Q: 可以直接用 Codex 生图而不看 prompt 吗？
A: 可以跳过 prompt 展示。明确说“直接生成 / 不展示 prompt / 使用本地模型”即可 waive prompt review。若这次请求没有点名风格、也没有给出要跟随的参考图，`fig-draw` 会先展示 6 张风格预览并停下，不调用生图。正式生成前仍会运行 render-ready 校验；缺 `style_selection` 或值为 `pending` 时不能出图。

### Q: 必须按顺序跑完整流水线吗？
A: 不需要。不必跑完整流水线，可只做分析（`fig-analyze`）或只做设计、prompt 和生图（`fig-draw`）。

### Q: 4.8.0 有什么变化？
A: 全面适配 Nano Banana 3（`gemini-nano-banana-3`，`google-genai >= 3.8.0` `v1beta`）：`FigureSpec@1` 扩充全部 14 种画幅比例与 `render_config` 字段，`validate_figure_spec.py` 新增四大 HTTP 400 陷阱静态门禁与高分草稿成本提醒，新增 `fig-draw/scripts/nano_banana.py`（纯标准库无损 PNG 二值掩码生成、2K 草稿 → 4K/8K 印刷 DPI 规划与五模式 `v1beta` 请求编译/执行）；`fig-pptx` 的 `ocr_erase.py` 升级四通道 RGBA 保透明抹字与 `--emit-mask`，`layout_guard.py` / `compose_pptx.py` / `compose_svg.py` 原生支持 `layers[]` 多图层合成，新增 `fig-pptx/scripts/nb3_layers.py` 打通 3–6 层 RGBA 拆解包与 `SVG_LAYERING` 分层矢量直转多图层可编辑 `.pptx`，并附带 16 题三阶段爬山基准 `evals/run_nb3_eval.py` 及 7 份画廊示例 `render_config` 升级。

### Q: 4.7.0 有什么变化？
A: `fig-pptx` 默认主通道升级为 `ocr_erase.py` 本地 OCR（macOS 零依赖 Apple Vision，跨平台轻量 `rapidocr` ONNX）+ 确定性外环中值/笔画掩码抹字（非文字区 0% 像素漂移），支持对齐 `FigureSpec`（含 `topology.*`）并自动标记疑似数学公式与低置信度框 `needs_review`；`compose_pptx.py` 内置纯标准库 OpenXML 写出器与竖排 `vert270` 支持，新增 `compose_svg.py` 同源导出混合矢量 `.svg`/`.pdf`，`pick_font.py` 解除对 `fc-list` 的硬依赖；`fig-draw` 优化了单目标极简局部编辑规范与纯色杂物确定性清理分流，并新增 15 图三变体基准评测 `evals/run_fig_pptx_eval.py`。

### Q: 4.6.0 有什么变化？
A: 精简并统一了 `fig-draw/SKILL.md` 与提示词参考文档（合并重叠指导、移除重复否定禁令，并修复内置 `.spec.json` 中的 LaTeX 源码残留）；新增 `init_render_audit.py` 一键完成图片去元数据、SHA-256 绑定与 `RenderAudit@2` 账本初始化；修复了 macOS `/var`/`/tmp` 软链误报和 `fig-pptx` 跨平台字体选择；为 `fig-pptx` 新增纯色底免抠图单图通道与差分自动文本框定位 `detect_text_boxes.py`；并补齐了 `fig-draw/references/vector-backends.md` 矢量渲染分支与 `evals/` 评测套件。

### Q: 4.5.0 有什么变化？
A: 六个风格都还在。用户说「用默认 / 代选」，或图是业务方案机制图时，推荐现代柔彩空气风；现代前沿技术框线风只用于精确张量或网络拓扑的顶会正文图，不用来把柔彩图收成细黑线框。可见文字按印刷体外观来写。`fig-pptx` 不再把图切成图标格子再拼回去：接受后的可编辑 PPT 是一张完整框架加真文本框。含中文时 `--cjk` 会选到带 CJK 的字体；下标和上标用 DrawingML baseline 写出。

### Q: 4.4.0 有什么变化？
A: `fig1-text` 换成 `fig-pptx`。接受示意图并要求可编辑 PPT 之后，按背景、框架、图标、文本框四层重画；文字是唯一的文本，不再用色块盖旧字。源 PNG 不改。这是 4.4.0 当时的做法；4.5.0 起不再把图标切出来单放。

### Q: 4.3.0 有什么变化？
A: 可编辑 PPT 文字从 `fig-draw` 拆出，单独安装 `fig1-text`。4.4.0 已改为 `fig-pptx`。

### Q: 4.2.0 有什么变化？
A: 可编辑 PPT 文字当时并进 `fig-draw`。4.3.0 已把它拆回独立 skill。

### Q: 4.1.0 有什么变化？
A: 第一次出图前，没指定风格时必须先看 6 张预览并等用户选择。「直接画」只跳过 prompt 展示，不代替选风格。修图、已点名风格或有参考图时不再弹菜单。

### Q: 4.0.0 有什么变化？
A: 4.0.0 是结构合并、行为不变：原先 5 个 skill 并入现在的 `fig-draw` 与 `fig-analyze`。3.3.0 的校验仍然有效：FigureSpec 校验器直接读取 `figure-spec.schema.json`；`fig-draw` 自带校验器与元数据清理脚本，单独安装也能完成 render-ready 校验和交付前清理。可先构造、诊断或修订 prompt，也可直接调用 Codex `image_gen.imagegen`；生成遵守 prompt-review/hash 与可信工作区校验，每张新图执行 RenderAudit v2，最多两次定向编辑。未版本化旧 spec 与风格别名不再被接受，`--strict-v1` 保留但已不起作用。

## 引用

如果本技能包帮助了你的工作，可以这样引用：

```bibtex
@software{academic-figure-skills,
  author = {Azhi-ss},
  title = {Academic Figure Skills: AI-powered academic figure generation skill pack},
  year = {2026},
  url = {https://github.com/Azhi-ss/academic-figure-skills},
  version = {4.8.0}
}
```

## 许可证

MIT License

## 致谢

本项目受到 [LINUX DO](https://linux.do/) 社区的启发和支持。
