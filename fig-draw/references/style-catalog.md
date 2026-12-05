# 风格确认目录

第一次出图前，若用户没有点名风格、也没有给出要跟随的参考图，按本表展示全部预览并停下。预览图与本文件同在 skill 目录内，单独安装后仍然可用。展示时读取图片本身，让用户看到图，不要只给文件名。

修图、只改颜色、用户已点名风格、或参考图走 `reference-led` 时，不再展示这张菜单。

## 默认与推荐

六个风格都保留，菜单要全部展示。用户未点名风格时，不要偷偷改成某一种。

- 用户明确说「代选 / 用默认 / 你来挑」时：业务方案机制图、给业务方看的说明，用「现代柔彩空气风」（`pastel-airy-ui`）；只有内容明显是精确张量或网络拓扑的顶会正文图时，才改用「现代前沿技术框线风」（`classic-technical`）。把选定名称写入 `style_preset`，对应 profile 写入 `style_profile`，`style_selection` 记为 `waived`。
- 业务方案机制图、克制的演示 PPT：推荐「现代柔彩空气风」。白底、柔彩、卡片层次清楚（轻阴影或浅分层即可），按要讲清的机制来画，不为好看堆装饰，也不要过满插画或过跳配色。
- 「现代前沿技术框线风」用于精确张量、网络拓扑、需要克制印刷线条的顶会正文图。它不是业务演示的默认，也不能拿来把已定的柔彩空气风收成细黑线框，或去掉软阴影和柔彩。
- 「编辑手绘模块风」只在用户明确要求手绘、编辑插画或 agent-drawn 叙事时使用，不是默认。
- 「有色语义分区图示风」是颜色和材质层，可与其他布局组合；单独使用时是柔彩分区，不是业务演示的默认 surface。
- 「对比消融实验风」「双保真度引导闭环风」用于对应的科学叙事（左右对比、双保真闭环），不是通用默认。

| 名称 | style_profile | 预览 | 一行特征 | 何时用 |
|---|---|---|---|---|
| 现代柔彩空气风 | `pastel-airy-ui` | `previews/pastel_airy_ui_agentic_bo.jpg` | 白底、柔彩卡片、轻阴影或浅分层、克制留白 | 推荐默认；业务方案机制图、给业务方看的演示 |
| 现代前沿技术框线风 | `classic-technical` | `previews/modern_technical_vector_deepseek_mla.jpg` | 彩色张量条、注意力热力图、正交细线 | 精确张量 / 网络拓扑顶会正文图；不是业务演示默认 |
| 编辑手绘模块风 | `illustrated-modular` | `previews/illustrated_modular_agentic_matribo.jpg` | 柔彩非对称区、≥60% 无边框微场景、深靛蓝墨线与端正无衬线三级字重 | 用户明确要求编辑插画或手绘叙事时；不是默认 |
| 有色语义分区图示风 | `illustrated-modular` | `previews/paired_semantic_zones_dash.jpg` | 柔彩填色、同色深描边、语义色区 | 需要柔彩分区、但不需要手绘叙事时 |
| 对比消融实验风 | `classic-technical` | `previews/contrast_ablation_kan.jpg` | 左右对比分栏，突出差异曲线 | Baseline vs Ours、消融或双分支对比 |
| 双保真度引导闭环风 | `classic-technical` | `previews/dual_fidelity_loop_labo.jpg` | 上下双容器、冷暖配对、判定闭环 | 双保真 / 门禁闭环类科学叙事 |

路径相对于 `references/`。用户选定后把名称写入 `style_preset`，把表中的 profile 写入 `style_profile`，并把 `style_selection` 记为 `confirmed`。
