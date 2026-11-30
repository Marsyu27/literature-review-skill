# academic-deck-studio（参赛提交说明）

面向「学术 PPT 生成与编辑」的 Agent Skill：论文/提纲 → 页级骨架 → 可编辑 PPTX（生成）；
按指令压缩/扩写/换受众/换语言（编辑）；每轮版本留痕、逐轮 diff、随时回退（迭代）；
在给定模板约束内排布并经真实渲染逐页预览。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（两条工作流、目录约定、异常处理、自查方法）。
- 脚本（核心仅依赖 Python ≥3.8 标准库；LibreOffice 用于真实渲染；python-pptx 为可选增强）：
  - `scripts/ppt_ledger.py`：页级台账校验（页码证据、要点纪律、备注重叠、数字覆盖、页数/时长）
  - `scripts/pptx_build.py`：纯标准库 PPTX 构建器；`--template` 保留模板母版/主题
  - `scripts/deck_check.py`：包结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览 + 字体检查
  - `scripts/deck_edit.py`：**编辑与迭代**——move/drop/merge/rewrite 四类操作、
    数字不变式与术语一致性检查、changes 记录、幻灯片级 diff、按版本回退重建
- 主题预设：`styles/`（academic_light / academic_dark）。
- 规范：`references/`（页骨架、**编辑操作与版本规范**、**图表还原/重绘判定**、schema、
  导出合规、result 契约）。
- 示例：`examples/minimal/`（**合成示例**：v1 生成 → 一轮编辑 → v2 + diff，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
