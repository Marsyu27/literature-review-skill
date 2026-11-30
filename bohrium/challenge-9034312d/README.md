# apparatus-route-studio（参赛提交说明）

面向「实验装置与技术路线图」的 Agent Skill：材料 → "部件—接口—连接—步骤—阶段"结构化台账 →
布图 → 可编辑源文件 → 合规导出的可复核链路。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（仅依赖 Python ≥3.8 标准库；渲染器运行时自动探测）：
  - `scripts/apparatus_ledger.py`：台账校验——连接出→入方向、端口复用须声明 manifold、
    断头端口须声明边界、步骤编号连续唯一、阶段依赖无环、图中不得有台账无据的连接
  - `scripts/route_build.py`：分层可编辑 SVG——命名端口、物料/能量/信息三介质线型、
    步骤编号徽标、回流弧线、阶段泳道与里程碑菱形
  - `scripts/export_check.py`：导出合规检查与渲染器探测导出
- 规范：`references/`（装置语法、编号与路线布局、schema、导出合规、result 契约）。
- 示例：`examples/minimal/`（**合成示例**，完整命令序列与产物形态，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
