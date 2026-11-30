# sci-schematic-studio（参赛提交说明）

面向「科研示意图生成与编辑」的 Agent Skill：从来源材料到可编辑图稿、再到合规导出件的可复核链路。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（含调用步骤、目录约定、异常处理、自查方法）。
- 脚本：`scripts/ledger.py`（台账校验）、`scripts/svg_schematic.py`（分层 SVG 生成）、
  `scripts/chart_from_data.py`（数据驱动图表 + 图例映射）、`scripts/export_check.py`（导出合规检查）。
  仅依赖 Python ≥3.8 标准库与 matplotlib；渲染器运行时自动探测，无需安装固定软件。
- 规范：`references/`（图形语法、schema、导出合规、result.json 契约）。
- 示例：`examples/minimal/`（**合成示例**，演示完整命令序列与产物形态，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
