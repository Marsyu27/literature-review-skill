# sci-chart-studio（参赛提交说明）

面向「科研数据图表生成与编辑」的 Agent Skill：读源数据 → 出图 → 按规范调样式 → 校验标注 →
交付可编辑文件的可复核链路，每个图元可回溯到源数据行号。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（仅依赖 Python ≥3.8 标准库 + matplotlib，渲染器运行时自动探测）：
  - `scripts/data_profile.py`：源表剖析（列类型、缺失行号、量级、标签长度、单位提示）
  - `scripts/chart_build.py`：柱/折线/散点/箱线/热图/多面板，输出 SVG/PDF/PNG + 行级 mapping
  - `scripts/annotate_check.py`：实体命名、轴单位、图例-系列、误差/显著性、样本量、CJK 字体校验
  - `scripts/export_check.py`：导出合规检查与渲染器探测导出
- 样式预设：`styles/`（default、期刊单栏 85 mm、期刊双栏 178 mm），可复用可覆盖。
- 规范：`references/`（图型选择、schema、标注清单、导出合规、result.json 契约）。
- 示例：`examples/minimal/`（**合成示例**，演示完整命令序列与产物形态，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
