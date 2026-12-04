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

1. 读 `references/layers.md`，掌握**本地 OCR + 确定性抹字通道（默认优先）**与**三层色度抠图 / AI 擦字兜底通道**（复杂渐变/照片纹理背景）。
2. 在**用户工作区**建运行目录 `<workspace>/.fig-pptx/<run-id>/`（不要写进全局安装后的 skill 目录），复制 `source.png` 进去。完成条件：源图未被改写。
3. 运行 `python3 <fig-pptx>/scripts/pick_font.py --style <comic|hand|technical|serif>`（含中文必加 `--cjk`）选定字体家族（脚本已支持无 `fc-list` 时直扫系统字体目录）。
4. 优先运行 `python3 <fig-pptx>/scripts/ocr_erase.py --source "$RUN/source.png" --out-clean "$RUN/clean.png" --out-layout "$RUN/layout.json" --font "<字体家族>"`（若有 `FigureSpec` 文件则追加 `--spec "$RUN/spec.json"` 自动校对 OCR 文本，零生图调用直出 `clean.png` 与 `layout.json`）：
   - 若仅个别文字压在复杂纹理/渐变底上（`complex_bg_ratio` 偏高或目检有残留），再按 `references/layers.md` 降级走 AI 擦字 + `detect_text_boxes.py` 或三层色度抠图通道。
5. 核对 `layout.json` 中的每段文字（数学上下标写成 `runs` 的 `subscript`/`superscript`）后，执行 `layout_guard.py --strict` 与 `compose_pptx.py`（无 `python-pptx` 时自动走纯标准库 OpenXML 写出器，或用 `uv run --with pillow,numpy,python-pptx` 启用预览渲染）。完成条件：`pick_font.py`、`layout_guard.py --strict` 均退出码 0，并写出 `.pptx`。
6. 检查 `clean.png` 及合成结果与 `source.png` 并排目检。若字压住图形或出现双影/重字，修正 `layout.json` 后重合成一次，交付 `.pptx` 路径并诚实说明残余差异后停止。
