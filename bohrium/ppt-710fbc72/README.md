# template-fit-studio（参赛提交说明）

面向「学术 PPT 模板与格式适配」的 Agent Skill：模板清点（继承关系可查）→ 主题自适应生成
（色带映射模板 accent 色、继承模板字体）→ 版式约束（字号阶梯、等比缩放）→
整册批量一致性自动核验 → 真实渲染逐页预览。

- 入口与完整使用说明：**[SKILL.md](SKILL.md)**（调用步骤、目录约定、异常处理、自查方法）。
- 脚本（**全部仅依赖 Python ≥3.8 标准库**；LibreOffice 用于真实渲染；python-pptx 为可选增强）：
  - `scripts/tpl_inspect.py`：模板/产物清点——母版、版式、占位符几何、主题色板与字体、
    产物每页版式来源与 inheritance_verified
  - `scripts/pptx_build.py`：纯标准库 PPTX 构建器；**模板模式自动提取主题并自适应**
    （角色色带→accent 映射、模板字体继承、母版/版式保留重打包）
  - `scripts/tpl_check.py`：**模板符合性 + 整册批量一致性**——版式继承、主题色符合
    （off-theme 列出）、标题几何/页脚/页码统一、字号阶梯、图表纵横比（拉伸即 fail）、
    字体与模板主题一致
  - `scripts/ppt_ledger.py`：页级台账校验（页码证据、要点纪律、备注重叠、数字覆盖）
  - `scripts/deck_check.py`：包结构校验 + LibreOffice 真实转 PDF + 逐页 PNG 预览 + 字体检查
- 主题预设：`styles/`（academic_light / academic_dark）。
- 规范：`references/`（模板映射与继承、版式约束与字号阶梯、图表适配、schema、导出合规、
  result 契约）。
- 示例：`examples/minimal/`（**合成示例**：含现场生成合成模板的完整链路，非正式案例结果）。

依赖与安装：无额外安装；将本目录整体置于 `/skills/weekly-skill/` 即可被 Agent 调用。
版本 1.0.0（2026-11）。
