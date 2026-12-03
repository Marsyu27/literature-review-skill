# 期刊导出合规清单（阶段 5 依据）

`export_check.py` 自动执行下列检查并在 `export_report.json` 中逐项记录 pass/warn/fail。

## 可编辑性

1. SVG 必须是良构 XML（可被 Illustrator/Inkscape/LibreOffice 打开再编辑）。
2. 文字必须是真实 `<text>` 元素（可选取、可改字），不得转曲/描边化。
   matplotlib 图表用 `svg.fonttype="none"` 保证这一点。
3. 图层结构：`layer-panels / layer-lanes / layer-nodes / layer-edges / layer-legend`，
   每个实体一个命名分组 `<g id="node-...">`，改单个标签不需重画全图。

## 字体

4. 目标字体（常用 Arial/Helvetica）用 `fc-list`（font-discovery）核实是否可用；
   缺失时选同族替代（如 Liberation Sans、DejaVu Sans）并在报告中记录替换。
5. PDF 导出必须嵌入字体：matplotlib 用 `pdf.fonttype=42`（TrueType 嵌入）。
6. 字号：正文标签 ≥ 8 pt 等效（按目标物理尺寸折算），子图标签 10–16 pt 加粗。

## 线宽与尺寸

7. 所有描边 ≥ 0.5 pt（96 dpi 下 0.67 px）；低于此值在印刷中会断线，检查器给出 warn。
8. 画布宽度匹配目标栏宽：单栏 85 mm ≈ 321 px；1.5 栏 ≈ 114–120 mm；双栏 178 mm ≈ 673 px。
   用 `--target-width-mm 85` 让检查器核对。**v1.6.1 起可传 `--ledger /app/work/ledger.json`**：
   检查器自动读取 constraints[] 中 `kind=export` 的 `85 mm`、`300 dpi`、`PDF+PNG` 要求并应用；
   显式 `--target-width-mm/--dpi/--formats` 优先于台账，报告的 `constraints.applied_from_ledger`
   记录哪些值来自台账。

## 位图导出

9. PNG/TIFF 位图分辨率：线条图 ≥ 600 dpi，组合图 ≥ 300 dpi（用 `--dpi` 控制）。
10. 色彩空间：默认 RGB；若案例要求 CMYK，在 `uncertainty` 中说明转换方式
    （本工具链输出 RGB，CMYK 转换需在排版阶段完成，如实记录）。

## 渲染器探测链（运行时自动）

SVG→PDF/PNG：`rsvg-convert → inkscape → cairosvg → LibreOffice(office-renderer)`；
仅拿到 PDF 时用 `pdftoppm/pdftocairo`（pdf-render-tool）转 PNG 预览。
全部不可用时：交付 SVG 源文件，导出件状态记 `failed` 并列出探测记录——**不伪造导出件**。

## 产物真实性与完整性（v1.6.3）

- 渲染器只写本次新建的临时目录；所有检查通过后才以 `os.replace` 原子发布，
  预存旧文件、空文件、符号链接和硬链接均不计入本次产物。
- PDF 必须非空且有 `%PDF`；PNG 必须非空且有完整 8 字节签名。
- PNG 直接解析 IHDR 与 pHYs（含 CRC）：实际像素与画布×DPI 相符，pHYs 必须为米制且
  换算 DPI 达到请求值；尺寸容差每轴 max(4 px, 0.5%)，DPI 容差 max(0.02, 0.1%)。
- pdffonts 可用时，含文字的 SVG 所导出 PDF 必须有字体且全部 `emb=yes`；
  pdffonts 不可用时明确记 `warn: cannot verify`，不伪造字体通过结论。

## 交付前自查（每项对应报告中的一条记录）

- [ ] `svg_wellformed` pass
- [ ] `editable_text` pass（text 元素数 > 0）
- [ ] `font_declared` / `font_available` 无未说明的替换
- [ ] `min_stroke_width` pass
- [ ] `canvas_width` 与目标栏宽一致
- [ ] PDF + PNG 导出真实存在且非空
- [ ] 预览 PNG 由导出件真实渲染（pdftoppm），不是另画的示意图
