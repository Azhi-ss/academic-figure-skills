# 图层重建、自动定位与合成参考

支持两条通道，均保持整张示意图为一整张图（不切格子、不另做图标表、不改源 PNG）。所有运行产物写在 `<workspace>/.fig-pptx/<run-id>/`（设 `RUN=<workspace>/.fig-pptx/<run-id>`，`S=<fig-pptx>/scripts`）。

## 1. 探测底色与通道选择

```bash
python3 "$S/probe_palette.py" "$RUN/source.png"
```

输出会报告 `solid_canvas`（`true`/`false`）、`canvas_hex` 与 `recommended_key`：

- **通道 A：纯色底单图快速通道（`solid_canvas: true` 时优先）**
  适用于白底（`#FFFFFF`）或纯色底的 `pastel-airy-ui` / `classic-technical` / `illustrated-modular`。直接擦除普通文字，**无需色度抠图**，完整保留柔彩卡片微弱阴影与抗锯齿边缘。
  擦字提示词：
  ```text
  以刚刚显示的这张图片作为唯一编辑目标，仅擦除所有普通可读文字标签，完整保留原有纯色画布底色、卡片填充、浅阴影、连线、箭头、示意曲线与图标。位置、比例与颜色与源图一致，不要改动非文字区域。
  ```
- **通道 B：三层色度抠图通道（`solid_canvas: false` 或多色/纹理画布）**
  自下而上为 `background.png` → 透明整图 `frame.png` → 真文本框。背景与框架均不得使用 `recommended_key` 色值。
  - 背景提示词：
    ```text
    以刚刚显示的这张图片作为唯一编辑目标，在其基础上擦除，只保留画布底色，不要文字、图标、卡片、箭头或图表。
    ```
  - 框架提示词（把 `KEY` 换为 `recommended_key`）：
    ```text
    以刚刚显示的这张图片作为唯一编辑目标，在其基础上提取一整张框架。纯色背景，背景色值为 KEY。保留容器、原填充、标题条、连线、箭头、示意图表与原图标，形状、大小、位置与源图一致，全部留在这一张图里。不要普通文字，不拆成碎片，任何前景填充、描边或图标都不要使用 KEY。
    ```
  抠图命令：
  ```bash
  python3 "$S/chroma_key.py" --input "$RUN/frame_raw.png" --out "$RUN/frame.png" --preset frame-safe --scale 2 --force
  ```

渐变字、徽章装饰字或普通字体难以还原的艺术字可留在图面，不为它们再建重叠文本框。

## 2. 选字体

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

## 3. 自动提取精确文本框坐标（`detect_text_boxes.py`）

不必盲估每个框的像素位置：将 `source.png` 与无字图（通道 A 为 `clean.png`，通道 B 为 `frame_raw.png` 并传 `--key-color KEY`）做像素差分，直接生成带精确 `source_bbox`、`x/y/w/h`、`size_px` 和采样文字颜色的 `layout.json` 初稿：

```bash
# 通道 A（纯色底快速通道）
python3 "$S/detect_text_boxes.py" --source "$RUN/source.png" --clean "$RUN/clean.png" \
  --font "<pick_font 输出>" --solid-canvas --out "$RUN/layout.json"

# 通道 B（三层抠图通道）
python3 "$S/detect_text_boxes.py" --source "$RUN/source.png" --clean "$RUN/frame_raw.png" \
  --key-color "<KEY>" --font "<pick_font 输出>" --out "$RUN/layout.json"
```

随后对照 `source.png` 将 `texts[]` 中每个 `"TODO"` 替换为源图精确文字（不改写、不合并、只有标题加粗），并将数学上下标拆为 `runs`（例如 `{"text": "F", "italic": true}, {"text": "θ", "italic": true, "subscript": true}`；合成脚本通过 DrawingML `baseline` 自动缩放至约 65%）。

### `layout.json` 关键字段

```json
{
  "units": "fraction",
  "ref_width": 1376,
  "ref_height": 768,
  "background": "clean.png",
  "texts": [
    {"text": "Zone title", "x": 0.06, "y": 0.14, "w": 0.22, "h": 0.04,
     "source_bbox": [84, 108, 300, 32], "size_px": 18, "color": "#682008",
     "bold": true, "align": "center", "valign": "middle", "font": "<字体家族>"}
  ]
}
```

通道 B 需同时包含 `"background": "background.png"` 与 `"frame": "frame.png"`；不得出现 `icons` 字段。

## 4. 校验与合成

```bash
python3 "$S/layout_guard.py" "$RUN/source.png" "$RUN/layout.json" --strict
python3 "$S/compose_pptx.py" "$RUN/layout.json" "$RUN/figure.pptx" --preview-dir "$RUN/preview"
```

检查 `$RUN/preview/` 预览图与 `source.png` 是否一致，确认无遮挡或重影后交付 `$RUN/figure.pptx`。
