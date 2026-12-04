---
name: fig-pptx
description: >
  Convert an accepted academic diagram into an editable PowerPoint (.pptx) with a clean background or intact transparent frame plus native editable text boxes, without slicing icons into tiles or modifying the source PNG. Skip for quantitative plots whose data points must stay pixel-exact. 把学术示意图转为真文本框可编辑 PPTX。
metadata:
  version: "2.1.0"
---

# fig-pptx

把一张已经接受的学术示意图做成可编辑 PPTX。文字是真文本框，图形与图标保留在同一张整图里（不生成图标表，不把图切成格子或碎片再拼回去）。源 PNG 不修改。

## 入口

只在「用户已接受成图」且「明确要求可编辑 PPT」时开始（`fig-draw` 交付后询问得到肯定也算明确要求）。

- 图未交付、用户未回答、或不满意当前成图：停（改图交给 `fig-draw`）。
- 这是需要像素级保真数据点的定量结果图：停，并说明本流程会重绘图像层。

## 步骤

1. 读 `references/layers.md`，掌握**纯色底单图快速通道**（白底/纯色底直接擦字保留阴影，免色度抠图）与**三层色度抠图通道**（多色/纹理背景）。
2. 在**用户工作区**建运行目录 `<workspace>/.fig-pptx/<run-id>/`（不要写进全局安装后的 skill 目录），复制 `source.png` 进去。完成条件：源图未被改写。
3. 运行 `python3 <fig-pptx>/scripts/probe_palette.py "$RUN/source.png" --json`：
   - 若 `solid_canvas: true`（如纯白底 `#FFFFFF`）：走**单图快速通道**，只生成一张擦除全部普通文字、原样保留背景/卡片/阴影/连线/图标的 `clean.png`。
   - 否则：走**三层抠图通道**，生成 `background.png` 与以 `recommended_key` 为纯底的 `frame_raw.png`，再跑 `chroma_key.py` 抠出 `frame.png`。
4. 运行 `pick_font.py --style <comic|hand|technical|serif>`（含中文必加 `--cjk`）选定字体家族。先跑 `detect_text_boxes.py` 对比 `source.png` 与无字图自动提取精确 `source_bbox` 与前景色生成 `layout.json` 初稿，再核对并补全每段文字（数学上下标写成 `runs` 的 `subscript`/`superscript`）后，执行 `layout_guard.py --strict` 与 `compose_pptx.py`。完成条件：`pick_font.py`、`layout_guard.py --strict` 均退出码 0，并写出 `.pptx`。
5. 打开合成预览图与 `source.png` 并排目检。若字压住图形或出现双影/重字，修正 `layout.json` 后重合成一次，交付 `.pptx` 路径并诚实说明残余差异后停止。
