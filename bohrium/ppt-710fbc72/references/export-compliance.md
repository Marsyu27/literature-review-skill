# 导出与渲染合规清单

`deck_check.py` + `tpl_check.py` 分别写入 `deck_report.json` 与 `tpl_report.json`。

## 可编辑源文件（PPTX）

1. 合法 PPTX 包：zip 结构完整，`ppt/presentation.xml` 存在，全部 slide XML 可解析。
2. 页数与台账一致；每页都有备注页；文本为独立文本框、图片为独立嵌入元素。
3. **模板继承**：每页引用的 slideLayout 来自模板（tpl_inspect --deck 验证
   `inheritance_verified`）；母版/主题部件来自模板包。

## 真实渲染预览

4. LibreOffice（office-renderer）真实转换 PPTX → PDF；pdftoppm 逐页 PNG 预览
   （默认前 12 页）。预览必须由导出件渲染，**不伪造**。
5. LibreOffice 不可用：交付 PPTX + `render_failed` 报告（记录尝试过的命令）。

## 字体与换机稳定性

6. fc-list（font-discovery）核实模板主题字体（latin + ea）是否可用；
   缺失时记录替换情况；PPTX 内保留模板字体声明。
7. 字号全部落在字号阶梯内（tpl_check）；构建器对超长标题/要点/内容高度给出警告。

## 整册一致性（tpl_check 自动核验）

8. 标题栏/标题框几何全册唯一；页脚证据行覆盖全部内容页；页码连续；
   主题色符合（无 off-theme 配色）；图表纵横比偏差 ≤2%。

## 人工核版（逐页看预览）

- [ ] 模板主题（配色/字体/母版元素）真实出现在每一页，不只是封面
- [ ] 无文字溢出、无图表拉伸、无字体替换错位
- [ ] 图注编号与正文引用一致；页脚证据行与页码正确
- [ ] 讲稿备注可见且与页面文字不重复
