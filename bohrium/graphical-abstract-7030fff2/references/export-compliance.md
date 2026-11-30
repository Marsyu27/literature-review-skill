# 导出合规清单（阶段 5 依据）

`export_check.py` 逐项检查并写入 `export_report.json`（pass/warn/fail）。

## 可编辑源文件

1. SVG 良构，可被 Illustrator/Inkscape/LibreOffice 打开再编辑。
2. 文字为真实 `<text>`（可选取改字），不转曲。
3. 图层清晰：`ga-title / layer-panels / layer-panel-flow / layer-nodes / layer-edges /
   layer-charts / legend`；每个面板、实体、图表为命名分组。

## 字体

4. 目标字体（Arial/Helvetica 或期刊指定）经 fc-list（font-discovery）核实；缺失时同族替代并记录。
5. 中文标注：确认 CJK 字体可用（Noto Sans CJK/WenQuanYi），否则导出即方框；替代方案必记录。
6. 字号：标题 22、面板标题 13、正文 10–12、图注 9–10；任何 <9px 构建器警告。

## 尺寸与位图

7. 画布：默认 1200×675（16:9）；期刊给定像素/毫米尺寸时在 case 约束中调整并记录。
8. 位图分辨率 ≥300 dpi（`--dpi`）；线条为主建议 600。
9. 全部描边 ≥0.5 pt（96 dpi 下 0.67 px）。
10. 色彩：默认 RGB；灰度打印可分辨性由构建器对角色色做亮度差检查。

## 渲染器探测链

SVG→PDF/PNG：`rsvg-convert → inkscape → cairosvg → LibreOffice(office-renderer)`；
只有 PDF 时用 `pdftoppm/pdftocairo` 出 PNG 预览。全部不可用：交付 SVG，报告
`export_failed` 与探测记录——**不伪造导出件/预览**。

## 交付前自查

- [ ] svg_wellformed / editable_text / min_stroke_width 全 pass
- [ ] 阅读顺序徽标与流向箭头完整（question→method→result→conclusion）
- [ ] 图例、色阶、单位与台账数据一致；图中数字都有来源
- [ ] 字体替换已记录；两次运行 fingerprint 一致
- [ ] PDF + PNG 真实存在；preview 由导出件渲染
