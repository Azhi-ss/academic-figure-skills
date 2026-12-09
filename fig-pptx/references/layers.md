# 图层重建、自动定位与合成参考

支持三条互补通道（默认单图无损抹字通道 A、Nano Banana 3 原生多图层/分层 SVG 通道 N、复杂底纹兜底通道 B），均严禁把图标切成碎块格子（禁止 `icons[]`）且绝不原地修改源输入文件。所有运行产物写在 `<workspace>/.fig-pptx/<run-id>/`（设 `RUN=<workspace>/.fig-pptx/<run-id>`，`S=<fig-pptx>/scripts`）。

> **运行环境提示**：`pick_font.py`、`ocr_erase.py`（macOS 原生 Vision）、`layout_guard.py`、`compose_pptx.py`（单图+文本框模式）与 `compose_svg.py` 均支持**零第三方依赖**直接用系统 `python3` 运行，且自动探测 `/opt/homebrew/bin` 或直扫系统字体目录（不再被缺失 `fc-list` 阻塞）。在 Linux / Windows 跨平台环境（或需生成 PNG 预览图、复杂 `shapes[]`）时，推荐直接用 `uv run --with rapidocr,onnxruntime,pillow,numpy,python-pptx python3 ...` 一键拉起轻量 ONNX OCR 与图像依赖。

## 1. 选字体

按画面字形运行 `pick_font.py`（只要含任何中文必须加 `--cjk`）：

| 源图字形 | `--style` | 说明 |
|---|---|---|
| 漫画、圆头、气泡字 | `comic` | macOS 可选 Comic Neue / Comic Sans MS / Chalkboard SE；Linux 优先 Comic Neue |
| 马克笔、手写体 | `hand` | 同类手写字体 |
| 框线、柔彩界面、无衬线 | `technical` | 含中文加 `--cjk` 选 Noto Sans CJK / PingFang SC / Hiragino Sans GB 等 |
| 衬线体 | `serif` | 含中文加 `--cjk` 选 Noto Serif CJK / Songti SC 等 |

```bash
python3 "$S/pick_font.py" --style technical --cjk
```

## 2. 通道 A（默认优先）：本地 OCR 定位 + 确定性背景色抹字（`ocr_erase.py`）

绝大多数纯色/卡片学术图（`pastel-airy-ui`、`classic-technical`、`illustrated-modular`）文字印在均匀底色上，**无需调用生图模型擦字**，彻底避免跨模型擦字漏擦、重绘漂移与像素差分误检：

```bash
python3 "$S/ocr_erase.py" \
  --source "$RUN/source.png" \
  --out-clean "$RUN/clean.png" \
  --out-layout "$RUN/layout.json" \
  --font "<pick_font 输出>" \
  --spec "$RUN/spec.json"   # 可选：自动遍历 FigureSpec visible_text 与 topology.* 校对文本
```

- **后端自动选择**：macOS 优先调系统自带零依赖 Apple Vision 框架（`--backend vision`），Linux / Windows 自动降级到纯 CPU 轻量的 `rapidocr`（`PP-OCRv4/v5` ONNX）或 `tesseract`。
- **公式与疑难框自动标记（`needs_review`）**：脚本会自动检测低置信度、西里尔形近字误识（如把 $\phi/\Pi_0$ 误读为 `Ф/По`）、括号失配、数学关系符与平铺上下标（如 `Xt+1`、`w11`），在该条目写入 `"needs_review": true` 与 `"review_reasons": [...]`，方便宿主多模态 Agent 精准定位那少数几个公式框拆成 `runs` 上下标，无需逐一排查全图普通标签。
- **确定性抹字策略**：对每个文字框外扩采样周边环像素：底色均匀（`p95 <= 18` 且无穿框暗线）直接用中值底色抹平；跨线条/渐变区自动切换字形笔画掩码局部边界插值修补（保住穿框箭线与边框）。
- **零重绘漂移**：所有非文字区域（卡片圆角、阴影、箭头、手绘图标）保持 100% 原图像素。

## 2.5 通道 N（Nano Banana 3 原生拆图层与分层 SVG）：`nb3_layers.py`

当源图由 **Nano Banana 3 (`gemini-nano-banana-3`)** 产出多图层 RGBA PNG 包（3–6 张全画布对齐并已自动补全被遮挡背景的透明图层）或 `task="svg_layering"` 分层矢量 `.svg` 时，直接走原生多图层合成通道，使导出的 `.pptx` 中**背景分区、模块卡片、箭头连线各自成为独立可移动/可设动画的图层**，且顶层文字全部转为原生可编辑文本框：

```bash
# N1. 消费 Nano Banana 3 的 3-6 张 RGBA 拆图层 PNG -> 多图层 PPTX + 分组 SVG
python3 "$S/nb3_layers.py" ingest-layers \
  --layers-dir "$RUN/nb3_layers" \
  --out-dir "$RUN" \
  --spec "$RUN/spec.json" \
  --font "<pick_font 输出>"

# N2. 消费 Nano Banana 3 的 SVG_LAYERING 分层矢量 SVG -> 校对后纯净 SVG + 多图层可编辑 PPTX
python3 "$S/nb3_layers.py" ingest-svg \
  --svg "$RUN/raw_nb3.svg" \
  --out-svg "$RUN/figure_clean.svg" \
  --out-pptx "$RUN/figure.pptx" \
  --out-layout "$RUN/layout.json" \
  --spec "$RUN/spec.json" \
  --font "Plus Jakarta Sans"
```

- **独立文字层智能识别**：若顶层为纯透明底文字层（文字框外不透明像素占比 `< 2.5%` 或文件名含 `typography`），自动提取 `texts[]` 并丢弃原始光栅文字层，底层已补全背景的视觉层保持 100% 原始像素。
- **四通道 RGBA 透明保真抹字**：`ocr_erase.py` 现已原生支持四通道 RGBA 透明底（文字悬在 `alpha=0` 透明区时直接抹回 `(0,0,0,0)` 纯透明，绝不打出白块或黑块），并支持 `--emit-mask "$RUN/edit_mask.png"` 导出等尺寸无损二值掩码供 Nano Banana 3 `masked_edit` 零漂移修补复杂底纹文字。
- **`layers[]` 多图层协议**：`layout.json`、`layout_guard.py --strict`、`compose_pptx.py`（含零依赖标准库 OpenXML 写出器）与 `compose_svg.py` 均原生支持 `layers: [{"id": "zones", "file": "layer_00.png", "role": "zones"}, ...]`（全画布对齐或带 `{x, y, w, h, source_bbox}` 的对象分割图层；仍严禁 `icons[]` 碎块切图）。

## 3. 通道 B（兜底）：AI 擦字 / 三层色度抠图 + 像素差分（`detect_text_boxes.py`）

仅当画面存在大面积复杂渐变/照片纹理背景（`probe_palette.py` 报 `solid_canvas: false`）或 `ocr_erase.py` 报告 `complex_bg_ratio` 偏高且目检擦除不净时使用：

```bash
python3 "$S/probe_palette.py" "$RUN/source.png"
```

- **单图 AI 擦字兜底**（`solid_canvas: true` 但文字压复杂局部底纹）：
  ```text
  以刚刚显示的这张图片作为唯一编辑目标，仅擦除所有普通可读文字标签，完整保留原有纯色画布底色、卡片填充、浅阴影、连线、箭头、示意曲线与图标。位置、比例与颜色与源图一致，不要改动非文字区域。
  ```
  再用 `detect_text_boxes.py` 做像素差分提取 `layout.json` 初稿：
  ```bash
  python3 "$S/detect_text_boxes.py" --source "$RUN/source.png" --clean "$RUN/clean.png" \
    --font "<pick_font 输出>" --solid-canvas --out "$RUN/layout.json"
  ```
- **三层色度抠图兜底**（`solid_canvas: false` 多色/纹理画布）：
  自下而上为 `background.png` → 透明整图 `frame.png` → 真文本框。背景与框架均不得使用 `recommended_key` 色值。
  - 背景提示词：
    ```text
    以刚刚显示的这张图片作为唯一编辑目标，在其基础上擦除，只保留画布底色，不要文字、图标、卡片、箭头或图表。
    ```
  - 框架提示词（把 `KEY` 换为 `recommended_key`）：
    ```text
    以刚刚显示的这张图片作为唯一编辑目标，在其基础上提取一整张框架。纯色背景，背景色值为 KEY。保留容器、原填充、标题条、连线、箭头、示意图表与原图标，形状、大小、位置与源图一致，全部留在这一张图里。不要普通文字，不拆成碎片，任何前景填充、描边或图标都不要使用 KEY。
    ```
  - 抠图与差分提取：
    ```bash
    python3 "$S/chroma_key.py" --input "$RUN/frame_raw.png" --out "$RUN/frame.png" --preset frame-safe --scale 2 --force
    python3 "$S/detect_text_boxes.py" --source "$RUN/source.png" --clean "$RUN/frame_raw.png" \
      --key-color "<KEY>" --font "<pick_font 输出>" --out "$RUN/layout.json"
    ```

渐变字、徽章装饰字或普通字体难以还原的艺术字可留在图面，不为它们再建重叠文本框。

## 4. 核对 `layout.json`、校验与合成

优先检查带有 `"needs_review": true` 的条目，核对 `texts[]` 中每段文字（不改写、不合并、只有标题加粗），并将数学上下标拆为 `runs`（例如 `{"text": "F", "italic": true}, {"text": "θ", "italic": true, "subscript": true}`；合成脚本通过 DrawingML `baseline` 自动缩放至约 65%，竖排框 `"rotated": true` 自动写入 `vert="vert270"`）。

### `layout.json` 关键字段

```json
{
  "units": "fraction",
  "ref_width": 1376,
  "ref_height": 768,
  "background": "clean.png",
  "needs_review_count": 1,
  "texts": [
    {"text": "Zone title", "x": 0.06, "y": 0.14, "w": 0.22, "h": 0.04,
     "source_bbox": [84, 108, 300, 32], "size_px": 18, "color": "#682008",
     "bold": true, "align": "center", "valign": "middle", "font": "<字体家族>"}
  ]
}
```

通道 B 三层模式需同时包含 `"background": "background.png"` 与 `"frame": "frame.png"`；不得出现 `icons` 字段。

```bash
python3 "$S/layout_guard.py" "$RUN/source.png" "$RUN/layout.json" --strict
python3 "$S/compose_pptx.py" "$RUN/layout.json" "$RUN/figure.pptx" --preview-dir "$RUN/preview"
# 同源导出混合矢量文字 SVG（及可选 PDF，适合 Overleaf / LaTeX / Figma）
python3 "$S/compose_svg.py" "$RUN/layout.json" "$RUN/figure.svg"
# 若本机装有 rsvg-convert / inkscape / cairosvg，可追加 --out-pdf "$RUN/figure.pdf"
```

检查 `$RUN/clean.png` 与 `$RUN/preview/`（若有 Pillow）与 `source.png` 是否一致，确认无遮挡或重影后交付 `$RUN/figure.pptx`。
