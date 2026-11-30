# 导出合规清单（阶段 5 依据）

`export_check.py` 逐项检查并写入 `export_report.json`（pass/warn/fail）。

## 可编辑源文件

1. SVG 良构，可被 Illustrator/Inkscape/LibreOffice/draw.io 打开再编辑。
2. 文字为真实 `<text>`（可选取改字），不转曲；中文标签不乱码（先过 CJK 字体检查）。
3. 图层清晰：`layer-panels / layer-stages / layer-nodes / layer-edges / legend`；
   每个部件一个命名分组，端口、编号徽标在分组内，改单个标注不重画全图。

## 字体

4. 目标字体（Arial/Helvetica 或模板指定）经 fc-list（font-discovery）核实；缺失时同族替代并记录。
5. **中文标注**：必须先确认 CJK 字体（Noto Sans CJK / WenQuanYi）可用；无 CJK 字体时
   中文导出即方框——改用可用 CJK 字体或经确认改英文标注，二选一必记录。
6. PDF 嵌入字体（导出链用 LibreOffice 时自动嵌入；matplotlib 链用 fonttype=42）。

## 线宽、尺寸、位图

7. 全部描边 ≥0.5 pt（96 dpi 下 0.67 px）；主流路 3.0 px 物料线不得低于 2.0。
8. 画布匹配用途：投稿栏宽 85/178 mm（`--target-width-mm`）；汇报用 16:9 画布则注明。
9. 位图分辨率 ≥300 dpi（`--dpi`）；汇报投影建议 ≥150 dpi 起步。
10. 色彩：默认 RGB；配色需区分介质（深灰/橙/蓝），色盲可读。

## 渲染器探测链

SVG→PDF/PNG：`rsvg-convert → inkscape → cairosvg → LibreOffice(office-renderer)`；
只有 PDF 时用 `pdftoppm/pdftocairo` 出 PNG 预览。全部不可用：交付 SVG，报告
`export_failed` 与探测记录——**不伪造导出件/预览**。

## 交付前自查

- [ ] svg_wellformed / editable_text / min_stroke_width 全 pass
- [ ] 中文无方框；字体替换已记录
- [ ] 图例只含图中真实出现的线型与符号
- [ ] 每条连接可回溯台账 connection，每个编号可回溯台账 step
- [ ] PDF + PNG 真实存在；preview 由导出件渲染
