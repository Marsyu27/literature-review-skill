# 页级证据映射与图表引用规则

## 映射粒度

每条要点、每张图、每个数据主张必须登记：`file`（论文文件名）+ `page`（PDF 页码）+
定位锚点（`figure` 编号 / `table` 编号 / `section` 章节 / `quote` 原文摘录）。

- 要点来源：页码必填，quote 建议填（证明该要点确有出处）。
- 图表来源：页码 + 图/表编号必填（"Fig. 2"），caption 保留原图注要点与单位。
- 数据主张：页码 + quote（含数值的原文句子）。

## 页脚证据行

构建器自动生成每页页脚：`Evidence: paper.pdf p.2, p.4 | Fig. 2 (p.4)`。
页脚只展示摘要；**完整映射写入 provenance.json**：

```json
{"deck": "deck.pptx",
 "slides": [{"seq": 4, "role": "results", "claim": "页标题",
   "evidence": [{"bullet": "...", "locator": {"file": "paper.pdf", "page": 5, "quote": "..."}},
                 {"figure": "fig2.png", "locator": {"file": "paper.pdf", "page": 4, "figure": "Figure 2"}}]}]}
```

## 图表提取（论文 PDF → PNG）

1. 优先 `pdfimages -png paper.pdf assets/img` 提取嵌入位图，按页核对编号后重命名
   （`fig2_p4.png`——文件名带页码，防张冠李戴）。
2. 矢量图/整页图：用 pdf-render-tool 按页渲染后裁剪；记录"位图来源页"。
3. 扫描件/加密 PDF：无法提取时用整页截图 + 注明；加密 PDF 直接 partial 并说明。
4. 公式为图片：按图片嵌入并注明"公式为原文图片，未转写"。

## 引用一致性检查

- 页内提到的图编号（"见 Fig. 2"）必须与该页 figures 的编号一致（人工 + 台账核对）。
- 数据主张的数值/单位/条件与原文 quote 逐字一致；四舍五入规则写进 notes 或图注。
- 示意图（schematic）与实验数据图（measurement）在台账 `source.kind` 中区分，
  示意图上页时图注必须标明 "schematic"。

## 模板与占位符（template 模式）

- 给定模板/起始 deck 时：`--template` 保留其母版、配色与字体主题，内容页按主题重建；
  旧页面处理方式写入 changes.json。
- 检测到 python-pptx 时优先占位符级适配（填模板自带 title/content 占位符）；
  无 python-pptx 时用主题保留重打包并在报告中记录降级原因——两条路径都如实记录。
