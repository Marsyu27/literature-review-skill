# graphical-abstract-studio（参赛提交说明）

面向「Graphical Abstract（图形摘要）」的 Agent Skill：材料 → 面板-要点 storyline → 视觉通道编码 →
确定性版式 → 可编辑源文件 → 合规导出的可复核、可复现链路。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（仅依赖 Python ≥3.8 标准库；渲染器运行时自动探测）：
  - `scripts/ga_ledger.py`：storyline 台账校验——角色覆盖（question/method/result/conclusion）、
    要点来源与单页承载力、数据单位、通道映射、图中不得有无来源数字
  - `scripts/ga_build.py`：确定性单页 GA SVG——四角色色带面板、阅读顺序徽标与流向箭头、
    迷你条形图（长度通道）、色阶（颜色通道）、灰度可分辨性检查、spec 指纹（复现性证据）
  - `scripts/export_check.py`：导出合规检查与渲染器探测导出
- 版式模板：`layouts/`（flow_1x4 横向四联、grid_2x2 田字格）。
- 规范：`references/`（storyline 规则、视觉通道、版式模板、schema、导出合规、result 契约）。
- 示例：`examples/minimal/`（**合成示例**，完整命令序列与产物形态，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
