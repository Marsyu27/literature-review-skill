# 期刊导出合规清单（阶段 5 依据）

`export_check.py` 逐项检查并写入 `export_report.json`（pass/warn/fail）。

## 可编辑源文件

1. SVG 良构，可被 Illustrator/Inkscape/LibreOffice 打开再编辑。
2. 文字为真实 `<text>`（可选取改字）：matplotlib 端用 `svg.fonttype="none"` 保证不转曲。
3. 每个系列为独立图形对象，颜色/标签可单独修改；mapping.json 记录系列↔数据列行对应。

## 字体

4. 目标字体（常用 Arial/Helvetica）经 fc-list（font-discovery）核实；缺失时选同族替代
   （Liberation Sans / DejaVu Sans）并在报告记录替换。
5. PDF 嵌入字体：matplotlib `pdf.fonttype=42`（TrueType 嵌入）。
6. 中文标签：必须确认 CJK 字体可用，否则导出即方框——见 annotate_check 的 cjk_font 项。
7. 字号：按目标物理尺寸折算正文 ≥5–7 pt（styles/ 预设已按 85/178 mm 栏宽配好）。

## 线宽、尺寸、位图

8. 全部描边 ≥0.5 pt（96 dpi 下 0.67 px），低于此值印刷断线。
9. 画布匹配栏宽：单栏 85 mm、双栏 178 mm；`--target-width-mm` 核对。
10. 位图分辨率：组合图 ≥300 dpi、纯线条 ≥600 dpi（`--dpi`）。
11. 色彩空间：工具链输出 RGB；案例要求 CMYK 时在 uncertainty 说明转换在排版阶段完成。
12. 背景：默认白底；案例要求透明背景时在 spec 声明并记录。

## 渲染器探测链

SVG→PDF/PNG：`rsvg-convert → inkscape → cairosvg → LibreOffice(office-renderer)`；
只有 PDF 时用 `pdftoppm/pdftocairo`（pdf-render-tool）出 PNG 预览。
全部不可用：交付 SVG，报告 `export_failed` 与探测记录——**不伪造导出件/预览**。

## 交付前自查

- [ ] svg_wellformed / editable_text / min_stroke_width 全 pass
- [ ] 字体无未说明的替换；中文标签无乱码风险
- [ ] canvas_width 与目标栏宽一致
- [ ] PDF + PNG 真实存在；preview 由 PDF 渲染而来
- [ ] mapping.json 中每个系列都能回溯到源表行号
