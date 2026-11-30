# 导出合规清单（阶段 5 依据）

`export_check.py` 逐项检查并写入 `export_report.json`（pass/warn/fail）。

## 可编辑源文件

1. SVG 良构，可被 Illustrator/Inkscape/LibreOffice/draw.io 打开再编辑。
2. 文字为真实 `<text>`（可选取改字），不转曲；基因名保留斜体属性。
3. 图层清晰：`layer-panels / layer-compartments / layer-nodes / layer-edges / legend`；
   每个实体一个命名分组 `<g id="node-...">`，改单个标签不需重画全图。

## 字体

4. 目标字体（常用 Arial/Helvetica）经 fc-list（font-discovery）核实；缺失时选同族替代并记录。
5. 中文标签：确认 CJK 字体可用，否则导出即方框；替代方案必须记录。
6. 字号层级：子图标签 ≥ 实体标签 ≥ 边/图例标签；按物理尺寸折算正文 ≥8 pt 等效。

## 线宽、尺寸、位图

7. 全部描边 ≥0.5 pt（96 dpi 下 0.67 px）。
8. 画布与目标栏宽一致：单栏 85 mm ≈321 px，双栏 178 mm ≈673 px；`--target-width-mm` 核对。
9. 位图分辨率：机制图/组合图 ≥300 dpi（`--dpi 300` 起），印刷建议 600。
10. 色彩：默认 RGB；要求 CMYK 时在 uncertainty 说明转换在排版阶段完成。

## 渲染器探测链

SVG→PDF/PNG：`rsvg-convert → inkscape → cairosvg → LibreOffice(office-renderer)`；
只有 PDF 时用 `pdftoppm/pdftocairo`（pdf-render-tool）出 PNG 预览。
全部不可用：交付 SVG，报告 `export_failed` 与探测记录——**不伪造导出件/预览**。

## 交付前自查

- [ ] svg_wellformed / editable_text / min_stroke_width 全 pass
- [ ] 字体无未说明替换；斜体（基因）在导出件中保留
- [ ] 图例、配色、线宽与图面自洽（图例只含图中真实出现的样式）
- [ ] PDF + PNG 真实存在；preview 由 PDF 渲染
- [ ] 每个节点/边/编码可回溯台账（source_id），台账可回溯材料定位
