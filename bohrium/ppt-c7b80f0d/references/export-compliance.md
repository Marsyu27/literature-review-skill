# 导出与渲染合规清单（阶段 4 依据）

`deck_check.py` 逐项检查并写入 `deck_report.json`（pass/warn/fail）。

## 可编辑源文件（PPTX）

1. 合法 PPTX 包：zip 结构完整，`ppt/presentation.xml` 存在，全部 slide XML 可解析。
2. 页数与台账一致（`ledger_count_match`）；每页都有备注页（`notes_coverage`）。
3. 文本均为独立文本框（可逐字编辑），图片为独立嵌入元素（可替换），非整页位图截图。

## 真实渲染预览

4. LibreOffice（office-renderer）真实转换 PPTX → PDF；pdftoppm 逐页 PNG 预览
   （默认前 12 页，`--max-previews` 调整）。预览必须由导出件渲染，**不伪造**。
5. LibreOffice 不可用：交付 PPTX + `render_failed` 报告（记录尝试过的命令），状态如实。

## 字体与换机稳定性

6. fc-list（font-discovery）核实目标字体（Arial / Microsoft YaHei）；
   缺失时预览报告记录替换情况；PPTX 内保留原字体声明，中文回退 ea 字体已声明。
7. 字号层级：页标题 26、正文 16、图注 10.5、页脚 9（styles/ 预设）；
   构建器对超长标题/要点/内容高度给出行数估算警告，不自动缩到看不清的字号。

## 人工核版（逐页看预览）

- [ ] 无文字溢出文本框、无版面崩坏、无字体替换导致的错位
- [ ] 页脚证据行与页码存在且正确
- [ ] 图注编号与正文引用一致；示意图已注明 schematic
- [ ] 讲稿备注在备注页可见且与页面文字不重复
- [ ] 模板任务：模板主题（母版/配色/字体）被保留
