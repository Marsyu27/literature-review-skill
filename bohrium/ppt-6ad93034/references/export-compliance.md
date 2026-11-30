# 导出与渲染合规清单

`deck_check.py` 逐项检查并写入 `deck_report.json`（pass/warn/fail）。

## 可编辑源文件（PPTX）

1. 合法 PPTX 包：zip 结构完整，`ppt/presentation.xml` 存在，全部 slide XML 可解析。
2. 页数与台账一致（`ledger_count_match`）；每页都有备注页（`notes_coverage`）。
3. 文本均为独立文本框（可逐字编辑），图片为独立嵌入元素（可替换），非整页位图。

## 真实渲染预览

4. LibreOffice（office-renderer）真实转换 PPTX → PDF；pdftoppm 逐页 PNG 预览
   （默认前 12 页）。预览必须由导出件渲染，**不伪造**。
5. LibreOffice 不可用：交付 PPTX + `render_failed` 报告（记录尝试过的命令）。

## 模板与字体

6. 模板任务：`--template` 保留模板母版/配色/字体主题（重打包模式）；占位符级适配
   需要 python-pptx，两条路径都在 build_report.json 记录实际走法。
7. fc-list（font-discovery）核实 Arial / Microsoft YaHei；缺失时记录替换情况；
   PPTX 内保留原字体声明。字号层级：页标题 26、正文 16、图注 10.5、页脚 9；
   构建器对超长标题/要点/内容高度给出行数估算警告，不自动缩到看不清的字号。

## 版本导出

8. 每个交付版本单独导出（deck.vN.pdf + 逐页预览）；result.json 指明交付版本号。
9. 编辑任务的渲染记录按版本归档；任意旧版可用旧 ledger 重跑复现（确定性构建）。

## 人工核版（逐页看预览）

- [ ] 无文字溢出、无版面崩坏、无字体替换错位
- [ ] 页脚证据行与页码存在且正确
- [ ] 图注编号与正文引用一致；示意图已注明 schematic；重绘图注明 redrawn from
- [ ] 讲稿备注在备注页可见且与页面文字不重复
- [ ] 模板任务：模板主题被保留
